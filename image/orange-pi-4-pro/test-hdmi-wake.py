import ctypes as c
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from importlib import import_module
wake = import_module("test-mimo-wake")
base = Path("/sys/class/drm/card0-HDMI-A-1")
lib = c.CDLL(str(Path(__file__).resolve().parent / "drm/usr/lib/aarch64-linux-gnu/libdrm.so.2"), use_errno=True)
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

def main():
    if os.geteuid() != 0 or (base / "status").read_text().strip() != "connected":
        raise SystemExit("Run with sudo and the Mimo connected to HDMI-A-1.")
    cfg = json.loads(Path("/opt/steveos/frameos-smoke/frame.json").read_text())
    if cfg.get("bindHost") != "127.0.0.1" or not cfg.get("frameAccessKey"):
        raise SystemExit("The authenticated local FrameOS API is required.")
    connector = int((base / "connector_id").read_text())
    with open("/dev/dri/card0", "r+b", buffering=0) as card:
        fd = card.fileno()
        prop, initial = dpms_property(fd, connector)
        if initial != 0:
            raise SystemExit("HDMI-A-1 must start in DPMS On.")
        touch = os.open(wake.TOUCH, os.O_RDONLY | os.O_NONBLOCK)
        try:
            print("HDMI power test starts in 3 seconds. Keep hands off for at least 35 seconds. Then tap once.", flush=True)
            time.sleep(3)
            start = time.monotonic()
            if set_prop(fd, connector, prop, 3):
                raise OSError(c.get_errno(), "HDMI DPMS Off was rejected")
            try:
                print("Connector DPMS after Off:", (base / "dpms").read_text().strip(), flush=True)
                tapped = wake.wait_for_touch(touch, 60)
                print(f"Wake trigger: {'touch' if tapped else 'timeout'} at {time.monotonic()-start:.1f}s. DPMS before restore:",
                      (base / "dpms").read_text().strip(), flush=True)
            finally:
                if set_prop(fd, connector, prop, initial):
                    raise OSError(c.get_errno(), "HDMI DPMS On was rejected")
        finally:
            os.close(touch)
    url = "http://127.0.0.1:8787/event/setCurrentScene?" + urllib.parse.urlencode({"k": cfg["frameAccessKey"]})
    data = json.dumps({"sceneId": "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"}).encode()
    req = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=4) as response:
        print("FrameOS redraw HTTP", response.status)

if __name__ == "__main__":
    main()
