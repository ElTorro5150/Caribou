"""Read or change the P10S USB capture switch. Never open a PCM stream."""
from contextlib import ExitStack
import ctypes as c
from pathlib import Path


def _identity(card):
    if type(card) is not int or not 0 <= card < 32:
        raise ValueError("Invalid sound card")
    name = f"card{card}"
    path = Path("/sys/class/sound", name).resolve(strict=True)
    proc = Path("/proc/asound", name)
    identity = (path, path.stat().st_ino)
    if ((path / "id").read_text().strip() != "P10S"
            or (proc / "usbid").read_text().strip().lower() != "1234:5684"):
        raise OSError("Expected the P10S speakerphone")
    return identity


def _access(card, identity, wanted=None):
    # Address the single named switch directly. ALSA exposes 1 for enabled
    # even on USB controls whose hardware representation is inverted.
    lib = c.CDLL("libasound.so.2")
    ptr, integer, uint = c.c_void_p, c.c_int, c.c_uint

    def fn(name, result, *args):
        f = getattr(lib, "snd_ctl_" + name)
        f.restype, f.argtypes = result, args
        return f

    def check(rc):
        if rc < 0:
            raise OSError(-rc, "P10S microphone control failed")

    with ExitStack() as cleanup:
        handle = ptr()
        check(fn("open", integer, c.POINTER(ptr), c.c_char_p, integer)(
            c.byref(handle), f"hw:{card}".encode("ascii"), 0))
        cleanup.callback(fn("close", integer, ptr), handle)

        def element(kind):
            obj = ptr()
            check(fn(kind + "_malloc", integer, c.POINTER(ptr))(c.byref(obj)))
            cleanup.callback(fn(kind + "_free", None, ptr), obj)
            fn(kind + "_set_interface", None, ptr, integer)(obj, 2)  # SND_CTL_ELEM_IFACE_MIXER
            fn(kind + "_set_name", None, ptr, c.c_char_p)(obj, b"Mic Capture Switch")
            fn(kind + "_set_index", None, ptr, uint)(obj, 0)
            return obj

        info = element("elem_info")
        check(fn("elem_info", integer, ptr, ptr)(handle, info))
        if (fn("elem_info_get_type", integer, ptr)(info) != 1  # SND_CTL_ELEM_TYPE_BOOLEAN
                or fn("elem_info_get_count", uint, ptr)(info) != 1):
            raise OSError("Unexpected P10S capture switch")
        value = element("elem_value")
        check(fn("elem_read", integer, ptr, ptr)(handle, value))
        enabled = fn("elem_value_get_boolean", integer, ptr, uint)(value, 0)
        if enabled not in (0, 1) or _identity(card) != identity:
            raise OSError("P10S capture state unavailable")
        if wanted is not None and (not enabled) != wanted:
            fn("elem_value_set_boolean", None, ptr, uint, c.c_long)(value, 0, int(not wanted))
            check(fn("elem_write", integer, ptr, ptr)(handle, value))
        return not enabled


def get_mic_muted(card: int) -> bool:
    """Return True for muted. A failed read provides no assurance of mute."""
    return _access(card, _identity(card))


def set_mic_muted(card: int, muted: bool) -> bool:
    """Change capture only, then verify through a new handle on the same device."""
    if type(muted) is not bool:
        raise ValueError("Expected Boolean microphone mute")
    identity = _identity(card)
    _access(card, identity, muted)
    actual = _access(card, identity)
    if actual != muted:
        raise OSError("P10S microphone switch did not change")
    return actual
