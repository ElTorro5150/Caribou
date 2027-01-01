#!/usr/bin/env python3
"""One-shot panel power test for the Alpha 3 Mimo. Run at the frame."""
import fcntl
import json
import os
import select
import struct
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

TOUCH = "/dev/input/by-id/usb-MultimediaLink_Inc._SiS_HID_Touch_Controller-event-if00"
FBIOBLANK = 0x4611
FB_BLANK_UNBLANK = 0
FB_BLANK_POWERDOWN = 4
INPUT_EVENT = struct.Struct("@llHHi")


def wait_for_touch(fd, seconds):
    deadline = time.monotonic() + seconds
    while remaining := deadline - time.monotonic():
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            return False
        data = os.read(fd, INPUT_EVENT.size * 32)
        if not data:
            raise RuntimeError("Mimo input disconnected")
        if any((kind, code, value) == (1, 330, 1)
               for _, _, kind, code, value in INPUT_EVENT.iter_unpack(data)):
            return True
    return False


def main():
    if os.geteuid() != 0:
        raise SystemExit("Run this one-shot test with sudo")
    service = "steveos-frameos-smoke.service"
    pid = subprocess.check_output(["systemctl", "show", "-p", "MainPID", "--value", service], text=True).strip()
    if not pid.isdigit() or int(pid) == 0:
        raise SystemExit("Start the slideshow service before testing wake.")
    profile = json.loads(Path("/opt/steveos/frameos-smoke/frame.json").read_text())
    key = profile.get("frameAccessKey")
    if not key:
        raise SystemExit("Run the display ownership installer before testing wake.")
    with open("/dev/fb0", "r+b", buffering=0) as display:
        fd = os.open(TOUCH, os.O_RDONLY | os.O_NONBLOCK)
        try:
            print("The panel should go dark in three seconds. Tap once after it does.", flush=True)
            time.sleep(3)
            while select.select([fd], [], [], 0)[0]:
                if not os.read(fd, INPUT_EVENT.size * 32):
                    raise RuntimeError("Mimo input disconnected")
            try:
                fcntl.ioctl(display, FBIOBLANK, FB_BLANK_POWERDOWN)
            except OSError as error:
                raise SystemExit(f"Framebuffer power-down rejected: {error}") from error
            try:
                woke_on_touch = wait_for_touch(fd, 20)
            finally:
                fcntl.ioctl(display, FBIOBLANK, FB_BLANK_UNBLANK)
        finally:
            os.close(fd)
    url = "http://127.0.0.1:8787/event/setCurrentScene?" + urllib.parse.urlencode({"k": key})
    body = json.dumps({"sceneId": "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"}).encode()
    request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=4) as response:
        if json.load(response).get("status") != "ok":
            raise RuntimeError("FrameOS did not accept the redraw request")
    after = subprocess.check_output(["systemctl", "show", "-p", "MainPID", "--value", service], text=True).strip()
    if after != pid:
        raise RuntimeError("FrameOS process changed during the wake test")
    trigger = "touch" if woke_on_touch else "timeout"
    print(f"Panel unblanked after {trigger}; redraw accepted; FrameOS PID unchanged.")


if __name__ == "__main__":
    main()
