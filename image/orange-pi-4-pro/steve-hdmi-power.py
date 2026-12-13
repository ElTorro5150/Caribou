#!/usr/bin/python3
"""Fixed Orange Pi HDMI power backend for Steve's display scheduler."""
import ctypes as c
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

CONNECTOR = Path("/sys/class/drm/card0-HDMI-A-1")
PROFILE = Path("/opt/steveos/frameos-smoke/frame.json")
REDRAW_PENDING = Path("/run/steve-display-control/hdmi-redraw-pending")
SLIDESHOW = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
candidate_library = Path("/opt/steveos/frameos-smoke/drm/usr/lib/aarch64-linux-gnu/libdrm.so.2")
lib = c.CDLL(str(candidate_library) if candidate_library.is_file() else "libdrm.so.2", use_errno=True)

u32 = c.c_uint32
u64 = c.c_uint64
class Properties(c.Structure):
    _fields_ = [("count", u32), ("ids", c.POINTER(u32)), ("values", c.POINTER(u64))]
class PropertyHeader(c.Structure):
    _fields_ = [("id", u32), ("flags", u32), ("name", c.c_char * 32)]

def bind(name, result, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, args
    return fn

get_props = bind("drmModeObjectGetProperties", c.POINTER(Properties), c.c_int, u32, u32)
free_props = bind("drmModeFreeObjectProperties", None, c.POINTER(Properties))
get_prop = bind("drmModeGetProperty", c.POINTER(PropertyHeader), c.c_int, u32)
free_prop = bind("drmModeFreeProperty", None, c.POINTER(PropertyHeader))
set_prop = bind("drmModeConnectorSetProperty", c.c_int, c.c_int, u32, u32, u64)

def dpms_property(fd, connector):
    props = get_props(fd, connector, 0xc0c0c0c0)
    if not props:
        raise OSError(c.get_errno(), "Cannot enumerate HDMI connector properties")
    try:
        for i in range(props.contents.count):
            prop_id = props.contents.ids[i]
            prop = get_prop(fd, prop_id)
            if not prop:
                continue
            try:
                if prop.contents.name == b"DPMS":
                    return prop_id, props.contents.values[i]
            finally:
                free_prop(prop)
    finally:
        free_props(props)
    raise SystemExit("HDMI-A-1 exposes no legacy DPMS property.")

def redraw():
    profile = json.loads(PROFILE.read_text())
    key = profile.get("frameAccessKey")
    if profile.get("bindHost") != "127.0.0.1" or not isinstance(key, str) or not key:
        raise RuntimeError("Authenticated loopback FrameOS is required")
    query = urllib.parse.urlencode({"k": key})
    url = "http://127.0.0.1:8787/event/setCurrentScene?" + query
    data = json.dumps({"sceneId": SLIDESHOW}).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=4) as response:
        if json.load(response).get("status") != "ok":
            raise RuntimeError("FrameOS rejected the wake redraw")


def main():
    if sys.argv[1:] not in (["-s", "0"], ["-s", "1"]):
        raise SystemExit("Usage: steve-hdmi-power -s 0|1")
    desired = 0 if sys.argv[2] == "1" else 3  # DRM DPMS On or Off
    if (CONNECTOR / "status").read_text().strip() != "connected":
        raise RuntimeError("HDMI-A-1 is disconnected")
    connector = int((CONNECTOR / "connector_id").read_text())
    with open("/dev/dri/card0", "r+b", buffering=0) as card:
        fd = card.fileno()
        prop, current = dpms_property(fd, connector)
        if current != desired:
            if desired == 0:
                REDRAW_PENDING.touch(mode=0o600, exist_ok=True)
            if set_prop(fd, connector, prop, desired):
                raise OSError(c.get_errno(), "HDMI power change rejected")
    expected = "On" if desired == 0 else "Off"
    if (CONNECTOR / "dpms").read_text().strip() != expected:
        raise RuntimeError("HDMI connector did not reach the requested power state")
    if desired == 0 and REDRAW_PENDING.exists():
        redraw()
        REDRAW_PENDING.unlink()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Exceptions from urllib can include the authenticated URL.
        print(f"HDMI schedule backend failed: {type(error).__name__}", file=sys.stderr)
        raise SystemExit(1) from None
