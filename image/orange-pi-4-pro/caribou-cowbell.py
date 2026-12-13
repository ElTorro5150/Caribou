"""Play one local About cue. No network, shell, microphone or mixer changes."""
from array import array
import ctypes as ct
import hashlib
import math
import os
from pathlib import Path
import random
import stat
import sys
import time
import wave

CLIPS = Path("/usr/local/share/caribou/cowbell")
STATE = Path("/var/lib/caribou-cowbell")
DEVICE = "plughw:CARD=allwinnerhdmi,DEV=0"
RATE = 48000
MAX_FRAMES = RATE * 60
LIMIT = 7200  # about -13 dBFS


def strike():
    """A short metal strike with inharmonic modes and a soft onset."""
    samples = array("h")
    frames = RATE * 32 // 100
    for i in range(frames):
        t = i / RATE
        sound = (math.sin(math.tau * 553 * t) * math.exp(-13 * t)
                 + 0.78 * math.sin(math.tau * 829 * t) * math.exp(-17 * t)
                 + 0.48 * math.sin(math.tau * 1817 * t) * math.exp(-42 * t)
                 + 0.32 * math.sin(math.tau * 3263 * t) * math.exp(-98 * t))
        pulse = int(2560 * sound * min(1, i / 64, (frames - i) / 720))
        samples.extend((pulse, pulse))
    return samples.tobytes()


def flourish():
    hit = strike()
    # Two quick muted beats followed by a full, ringing hit.
    def muted(duration):
        sample = array("h", hit[:4 * (RATE * duration // 1000)])
        for i in range(1, 961):
            sample[-i] = sample[-i] * i // 960
        return sample.tobytes()
    return muted(168) + muted(215) + hit


def read_clip(path):
    """Load only bounded, uncompressed PCM16 files on little-endian ARM."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FRAMES * 4 + 65536:
            raise ValueError
        with wave.open(f, "rb") as wav:
            n, channels = wav.getnframes(), wav.getnchannels()
            if (not 0 < n <= MAX_FRAMES or channels not in (1, 2)
                    or wav.getframerate() != RATE or wav.getsampwidth() != 2
                    or wav.getcomptype() != "NONE"):
                raise ValueError
            samples = array("h", wav.readframes(n))
            if len(samples) != n * channels:
                raise ValueError
    peak = max(max(samples), -min(samples))
    if not peak:
        raise ValueError
    if peak > LIMIT:
        scale = LIMIT / peak
        samples = array("h", (int(s * scale) for s in samples))
    if channels == 1:
        stereo = array("h", [0]) * (2 * n)
        stereo[::2] = stereo[1::2] = samples
        samples = stereo
    return samples.tobytes()


def choose(clips, previous):
    # Compare actual audio so renaming or duplicating a file cannot repeat a quote.
    if not clips.is_dir() or clips.is_symlink():
        return flourish(), None
    paths = [p for p in clips.iterdir() if p.suffix.lower() == ".wav"
             and not p.is_symlink() and p.is_file()]
    random.SystemRandom().shuffle(paths)
    only = None
    for path in paths:
        try:
            pcm = read_clip(path)
        except (OSError, EOFError, wave.Error, ValueError):
            continue
        digest = hashlib.sha256(pcm).hexdigest()
        if digest != previous:
            return pcm, digest
        only = pcm
    return (only, previous) if only is not None else (flourish(), None)


def play(pcm, device=DEVICE):
    """Wait through hardware drain. The service holds its lock until this returns."""
    lib = ct.CDLL("libasound.so.2")
    ptr, integer, uint = ct.c_void_p, ct.c_int, ct.c_uint
    def bind(name, result, *args):
        fn = getattr(lib, "snd_pcm_" + name)
        fn.argtypes, fn.restype = args, result
        return fn
    def check(result):
        if result < 0:
            raise OSError("PCM unavailable")
    start = bind("open", integer, ct.POINTER(ptr), ct.c_char_p, integer, integer)
    nonblock = bind("nonblock", integer, ptr, integer)
    setup = bind("set_params", integer, ptr, integer, integer, uint, uint, integer, uint)
    write = bind("writei", ct.c_long, ptr, ptr, ct.c_ulong)
    recover = bind("recover", integer, ptr, integer, integer)
    drain = bind("drain", integer, ptr)
    close = bind("close", integer, ptr)
    handle = ptr()
    check(start(ct.byref(handle), device.encode("ascii"), 0, 1))  # playback, bail if busy
    try:
        check(nonblock(handle, 0))
        check(setup(handle, 2, 3, 2, RATE, 1, 60000))  # S16_LE, RW_INTERLEAVED, stereo
        buf = ct.create_string_buffer(pcm, len(pcm))
        pos, frames, retries = 0, len(pcm) // 4, 0
        while pos < frames:
            count = write(handle, ct.byref(buf, 4 * pos), frames - pos)
            if count > 0:
                pos += count
            elif count < 0 and retries < 3:
                check(recover(handle, count, 1))
                retries += 1
            else:
                raise OSError("PCM write failed")
        check(drain(handle))
    finally:
        close(handle)


def claim(lock, cue):
    import fcntl
    deadline = time.monotonic() + 0.45
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            # Only a very fast fifth tap may wait for the short first ding.
            if cue != "quote" or time.monotonic() >= deadline or os.pread(lock.fileno(), 4, 0) != b"ring":
                return False
            time.sleep(0.012)
        else:
            lock.seek(0)
            lock.truncate()
            lock.write(cue.encode("ascii"))
            lock.flush()
            return True


def run(cue, state=STATE, clips=CLIPS, player=play):
    if cue not in ("ring", "quote") or sys.byteorder != "little":
        raise ValueError
    with (state / "play.lock").open("a+b") as lock:
        if not claim(lock, cue):
            return
        if cue == "ring":
            player(strike())
            return
        last = state / "last"
        previous = last.read_bytes()[:64].decode("ascii", "ignore") if last.is_file() else ""
        pcm, digest = choose(clips, previous)
        player(pcm)
        if digest is not None:
            pending = state / "last.new"
            pending.write_bytes(digest.encode("ascii"))
            pending.replace(last)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("ring", "quote"):
        sys.exit(64)
    try:
        run(sys.argv[1])
    except (OSError, ValueError, AttributeError):
        print("Caribou audio cue unavailable.", file=sys.stderr)
