"""Short-lived puck feedback for Lou's Mimo. No audio or screen power control."""
from base64 import b64decode
from functools import lru_cache
import json
from math import sqrt
import os
from pathlib import Path
import stat
import struct
import threading
import time
import zlib

FB = Path("/sys/class/graphics/fb0")
STATUS = Path("/run/steve-display-control/status.json")
BUSY = tuple(Path(p) for p in (
    "/var/lib/steveos-first-run/pending", "/var/lib/caribou-restore/request",
    "/run/caribou-terminal/display-claimed", "/run/steveos-portal/display-claimed",
))
DURATION = 2.4
WIDTH, HEIGHT = 408, 92
LEFT, TOP = (1280 - WIDTH) // 2, 592
STRIDE = 5120
SKY, AMBER, MINT = (91, 206, 255), (255, 175, 92), (93, 230, 178)


def _awake():
    for path in BUSY:
        try:
            path.stat()
        except FileNotFoundError:
            continue
        return False
    status = json.loads(STATUS.read_bytes())
    return (isinstance(status, dict) and status.get("screenAwake") is True
            and status.get("applied") is True and not status.get("localRecoveryActive"))


def _check_display(fd):
    import fcntl
    device = os.fstat(fd)
    info = bytearray(160)
    fcntl.ioctl(fd, 0x4600, info, True)  # FBIOGET_VSCREENINFO
    layout = struct.unpack_from("20I", info)
    if not (stat.S_ISCHR(device.st_mode)
            and (FB / "dev").read_text().strip() == f"{os.major(device.st_rdev)}:{os.minor(device.st_rdev)}"
            and (FB / "name").read_text().strip() == "udldrmfb"
            and int((FB / "stride").read_text()) == STRIDE
            and layout[:8] == (1280, 800, 1280, 800, 0, 0, 32, 0)
            and layout[8:17] == (16, 8, 0, 8, 8, 0, 0, 8, 0)
            and (layout[18] == 0 or layout[17:20] == (24, 8, 0))):
        raise OSError("Unsupported volume display")


@lru_cache(maxsize=1)
def _sprites():
    # Antialiased icons and Ubuntu Medium labels from generate-volume-masks.py.
    atlas = zlib.decompress(b64decode(_MASKS))
    sprites = []
    start = 0
    for width, height in [(52, 52)] * 4 + [(296, 36)] * 5 + [(16, 36)] * 10 + [(25, 36)]:
        end = start + width * height
        sprites.append((width, atlas[start:end]))
        start = end
    return sprites


def _corner(y, h, r):
    return round(r - sqrt(r*r - max(0, r-y-.5, r-h+y+.5)**2))


def _render(volume, muted, mic_muted, kind):
    mic = kind == "mic"
    accent = (AMBER if mic_muted is not False else MINT) if mic else (AMBER if muted else SKY)
    # Palette indices 0..15 for labels, 16..31 for accents, 32 for the track.
    canvas = bytearray(WIDTH * HEIGHT)

    def stamp(slot, x, y, ink=0):
        width, data = _sprites()[slot]
        if ink:
            data = data.translate(bytes(range(ink, 256)) + bytes(ink))
        for pos in range(0, len(data), width):
            start = y * WIDTH + x
            canvas[start:start+width] = data[pos:pos+width]
            y += 1

    if mic:
        stamp(3 if mic_muted else 2, 18, 20, 16)
        stamp(8 if mic_muted is None else 7 if mic_muted else 6, 86, 28)
    else:
        stamp(1 if muted else 0, 18, 20, 16)
        stamp(5 if muted else 4, 86, 12)
        volume = max(0, min(100, volume))
        for index, digit in enumerate(reversed(str(volume))):
            stamp(9 + int(digit), 341 - index*16, 12, 16)
        stamp(19, 358, 12, 16)
        for y in range(12):
            inset = _corner(y, 12, 6)
            start = (57 + y) * WIDTH + 86
            canvas[start+inset:start+296-inset] = bytes([32]) * (296 - 2*inset)
            if not muted:
                end = min(296-inset, round(296*volume/100))
                if end > inset:
                    canvas[start+inset:start+end] = bytes([31]) * (end - inset)

    base = (12, 25, 47)
    colors = [tuple((a*(15-v)+b*v)//15 for a, b in zip(base, color))
              for color in ((248, 251, 255), accent) for v in range(16)] + [(61, 81, 110)]
    pixels = bytearray(b"\xff" * (WIDTH * HEIGHT * 4))
    for channel in range(3):
        pixels[channel::4] = canvas.translate(bytes(c[2-channel] for c in colors).ljust(256, b"\0"))
    rows = []
    for y in range(HEIGHT):
        edge = _corner(y, HEIGHT, 20)
        start, n = (y * WIDTH + edge)*4, WIDTH - edge*2
        row = pixels[start:start+n*4]
        border = (n if y < 2 or y >= HEIGHT-2 else 2 + _corner(y-2, HEIGHT-4, 18)-edge)
        row[:border*4] = row[-border*4:] = bytes((*reversed(accent), 255)) * border
        rows.append(((TOP+y)*STRIDE + (LEFT+edge)*4, bytes(row)))
    return rows


def _paint(fd, saved, rows):
    # FrameOS can replace the photo or redraw a menu at any time. Refresh the
    # saved background for each row it replaced, without stacking overlays.
    for offset, pixels in rows:
        current = os.pread(fd, len(pixels), offset)
        if len(current) != len(pixels):
            raise OSError("Short framebuffer read")
        if current == pixels:
            continue
        behind, last = saved.get(offset, (None, None))
        count = os.pwrite(fd, pixels, offset)
        saved[offset] = ((behind if current == last else current), pixels[:count] + current[count:])
        if count != len(pixels):
            raise OSError("Short framebuffer write")


def _restore(fd, saved):
    for offset, (behind, last) in saved.items():
        try:
            if os.pread(fd, len(last), offset) == last:
                os.pwrite(fd, behind, offset)
        except OSError:
            continue


class Overlay:
    """Coalesce wheel bursts. Never open or poll the screen while idle."""

    def __init__(self, hidden=None):
        self.hidden = hidden
        self.pending = None
        self.changed = threading.Event()
        self.stopped = False
        self.worker = threading.Thread(target=self._work, name="volume-display", daemon=True)

    def show(self, volume, muted=False, mic_muted=None, kind="volume"):
        if self.stopped:
            return
        self.pending = (time.monotonic()+DURATION, (int(volume), muted, mic_muted, kind))
        if self.worker.ident is None:
            self.worker.start()
        self.changed.set()

    def close(self):
        self.stopped = True
        self.changed.set()
        if self.worker.ident is not None:
            self.worker.join(timeout=1)

    def _visible(self):
        return not (self.hidden and self.hidden()) and _awake()

    def _work(self):
        while not self.stopped:
            self.changed.wait()
            self.changed.clear()
            if self.stopped:
                return
            try:
                if self._visible():
                    self._display()
            except (OSError, ValueError):
                # No access, display unplugged, missing/invalid status or mode change.
                continue

    def _display(self):
        fd = os.open("/dev/fb0", os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
        saved = {}
        try:
            _check_display(fd)
            last = None
            while not self.stopped and self._visible():
                self.changed.clear()
                deadline, state = self.pending
                if time.monotonic() >= deadline or self.stopped:
                    break
                if state != last:
                    rows = _render(*state)
                    last = state
                _paint(fd, saved, rows)
                # Check for a FrameOS redraw during the short popup only.
                self.changed.wait(min(.12, max(0, deadline-time.monotonic())))
        finally:
            _restore(fd, saved)
            os.close(fd)


_MASKS = b"""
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

"""
