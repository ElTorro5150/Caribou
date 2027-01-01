"""Punk Wolf USB controls for Caribou. Only consumer keys, never audio samples."""
import fcntl
import json
import os
from pathlib import Path
import runpy
import select
import signal
import struct
import threading
import time

LIB = Path("/usr/local/libexec")
AUDIO = Path("/var/lib/caribou-audio")
MARKER = AUDIO / "puck-mic-muted"
LOCK = Path("/run/steveos-wifi-picker/lock")
STATUS = Path("/run/caribou-puck/status.json")
EVENT = struct.Struct("@llHHi")
VOLUME_UP, VOLUME_DOWN, PLAY_PAUSE, MUTE = 115, 114, 164, 113
DOUBLE_CLICK = 0.48
LONG_PRESS = 1.0
VOLUME_BATCH = 0.10
STOP = threading.Event()


def read(path):
    return path.read_text(encoding="ascii").strip()


def connected():
    """Match one control and sound card under the same physical USB parent."""
    devices = []
    for p in Path("/sys/bus/usb/devices").iterdir():
        try:
            if read(p / "idVendor") == "1234" and read(p / "idProduct") == "5684":
                devices.append(p.resolve(strict=True))
        except (OSError, UnicodeError):
            continue
    if len(devices) != 1:
        return None
    usb = devices[0]
    audio = [n for n in range(4)
             if usb in Path("/sys/class/sound", "card%d" % n).resolve().parents
             and read(Path("/sys/class/sound", "card%d" % n, "id")) == "P10S"]
    inputs = [p for p in Path("/sys/class/input").glob("event*")
              if usb in p.resolve().parents and read(p / "device/name") == "MV-SILICON P10S"]
    if len(audio) != 1 or len(inputs) != 1:
        return None
    return audio[0], inputs[0]


def open_control(node):
    # Passive subscription only. Never grab a keyboard, a touchscreen or the puck.
    fd = os.open(Path("/dev/input") / node.name, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        ident = bytearray(8)
        fcntl.ioctl(fd, 0x80084502, ident)  # EVIOCGID
        if struct.unpack("HHHH", ident)[:3] != (3, 0x1234, 0x5684):
            raise OSError("Device changed during open")
        keys = bytearray(96)
        fcntl.ioctl(fd, 0x80604521, keys)  # EVIOCGBIT(EV_KEY, 96)
        supported = int.from_bytes(keys, "little")
        if supported & ((1 << 64) - 1) or any(not (supported >> k & 1)
                                              for k in (PLAY_PAUSE, VOLUME_UP, VOLUME_DOWN)):
            raise OSError("Unexpected consumer control")
        fcntl.ioctl(fd, 0x400445a0, struct.pack("i", time.CLOCK_MONOTONIC))  # EVIOCSCLOCKID
        return fd
    except BaseException:
        os.close(fd)
        raise


class Gestures:
    """Process the kernel's event times, including releases in the same read."""
    def __init__(self, emit):
        self.emit = emit
        self.down = None
        self.click_due = None
        self.level_due = None
        self.delta = 0

    def flush_volume(self):
        delta, self.delta = self.delta, 0
        self.level_due = None
        if delta:
            self.emit("volume", delta)

    def advance(self, now):
        if self.level_due is not None and now >= self.level_due:
            self.flush_volume()
        if self.click_due is not None and now >= self.click_due:
            self.click_due = None
            self.emit("speaker", 0)
        if self.down is not None and now - self.down > 12:
            self.down = None

    def event(self, when, kind, key, value):
        if kind == 0 and key == 3:  # SYN_DROPPED. Never infer a release after lost data.
            raise OSError("Control events lost")
        if kind != 1 or value not in (0, 1):
            return
        self.advance(when)
        if key in (VOLUME_DOWN, VOLUME_UP) and value == 1:
            # One physical turn can generate many USB pulses. Batch disk writes.
            self.delta += 1 if key == VOLUME_UP else -1
            if self.level_due is None:
                self.level_due = when + VOLUME_BATCH
        elif key == MUTE and value == 1:
            self.flush_volume()
            self.click_due = None
            self.emit("speaker", 0)
        elif key == PLAY_PAUSE:
            if value == 1 and self.down is None:
                self.down = when
            elif value == 0 and self.down is not None:
                duration, self.down = when - self.down, None
                if not 0 <= duration <= 12:
                    return
                self.flush_volume()
                # This P10S emits ~1 ms clicks and no hold report. It does
                # report both taps. Accept true holds on revisions that send them.
                if duration >= LONG_PRESS or self.click_due is not None:
                    self.click_due = None
                    self.emit("mic", 0)
                else:
                    self.click_due = when + DOUBLE_CLICK

    def timeout_ms(self, now):
        due = [v for v in (self.click_due, self.level_due) if v is not None]
        return max(1, min(1000, int((min(due) - now) * 1000) + 1)) if due else 1000


def persist_mute(muted):
    # A marker means explicitly muted. Its absence never forces capture on.
    if muted:
        with MARKER.open("wb") as f:
            f.write(b"muted\n")
            f.flush()
            os.fsync(f.fileno())
    else:
        MARKER.unlink(missing_ok=True)
    if os.name != "posix":  # The build PC runs isolated preference tests on NTFS.
        return
    directory = os.open(AUDIO, os.O_DIRECTORY | os.O_RDONLY | os.O_CLOEXEC)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def state(**fields):
    temp = STATUS.with_suffix(".new")
    temp.write_text(json.dumps(dict(fields, updated=int(time.time()))) + "\n", encoding="ascii")
    temp.replace(STATUS)


class Controls:
    def __init__(self, card, audio, mic, overlay):
        self.card, self.audio, self.mic, self.overlay = card, audio, mic, overlay
        self.mic_muted = None
        self.problem = False

    def read_mic(self):
        if MARKER.exists():
            self.mic_muted = self.mic["set_mic_muted"](self.card, True)
        else:
            self.mic_muted = self.mic["get_mic_muted"](self.card)

    def toggle_mic(self):
        self.read_mic()
        if self.mic_muted:
            # Unmute requires an explicit gesture. Roll back on persistence failure.
            try:
                self.mic["set_mic_muted"](self.card, False)
                persist_mute(False)
            except OSError:
                self.mic["set_mic_muted"](self.card, True)
                raise
        else:
            try:
                persist_mute(True)
            finally:
                self.mic["set_mic_muted"](self.card, True)
        self.read_mic()

    def speaker(self, kind, delta):
        with LOCK.open("a") as guard:
            fcntl.flock(guard, fcntl.LOCK_EX)
            status = self.audio["audio_status"]()
            if kind == "volume":
                level = max(0, min(100, status["volume"] + delta))
                return self.audio["set_audio"](volume=level)
            return self.audio["set_audio"](muted=not status["muted"])

    def notify(self, kind, settings):
        self.record(kind, settings)
        self.overlay.show(settings["volume"], settings["muted"], self.mic_muted, kind)

    def record(self, kind, settings):
        state(connected=True, card=self.card, event=kind, volume=settings["volume"],
              muted=settings["muted"], mic_muted=self.mic_muted)

    def refresh(self):
        try:
            self.read_mic()
        except (OSError, ValueError):
            self.mic_muted = None
        if self.mic_muted is None and not self.problem:
            print("Puck microphone state unknown", flush=True)
        self.problem = self.mic_muted is None

    def action(self, kind, delta):
        if kind == "mic":
            try:
                self.toggle_mic()
            except (OSError, ValueError):
                print("Check puck microphone switch", flush=True)
                self.mic_muted = None
                self.problem = True
            settings = self.audio["audio_status"]()
        else:
            settings = self.speaker(kind, delta)
            self.refresh()
        self.notify(kind, settings)


def listen(fd, ctl):
    queue = select.poll()
    queue.register(fd, select.POLLIN)
    keys = Gestures(ctl.action)
    ctl.refresh()
    ctl.record("ready", ctl.audio["audio_status"]())
    while not STOP.is_set():
        for _, flags in queue.poll(keys.timeout_ms(time.monotonic())):
            if flags & (select.POLLERR | select.POLLHUP | select.POLLNVAL):
                return
            events = os.read(fd, EVENT.size * 128)
            if not events or len(events) % EVENT.size:
                return
            for sec, usec, typ, code, val in EVENT.iter_unpack(events):
                keys.event(sec + usec / 1e6, typ, code, val)
        keys.advance(time.monotonic())
        if ctl.problem and MARKER.exists():
            ctl.refresh()
            if not ctl.problem:
                ctl.record("restored", ctl.audio["audio_status"]())


def main():
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    audio = runpy.run_path(str(LIB / "caribou-cowbell.py"))
    mic = runpy.run_path(str(LIB / "caribou-puck-mic.py"))
    overlay = runpy.run_path(str(LIB / "caribou-volume-overlay.py"))["Overlay"]()
    try:
        state(connected=False)
        while not STOP.is_set():
            attached = None
            try:
                attached = connected()
                if attached:
                    card, event = attached
                    fd = open_control(event)
                    try:
                        listen(fd, Controls(card, audio, mic, overlay))
                    finally:
                        os.close(fd)
            except (OSError, ValueError) as exc:
                # A disappearing USB endpoint or a late ALSA node is recoverable.
                if attached:
                    print("Puck control unavailable:", str(exc)[:96], flush=True)
            if attached:
                state(connected=False)
            STOP.wait(1.5)
    finally:
        overlay.close()


if __name__ == "__main__":
    main()
