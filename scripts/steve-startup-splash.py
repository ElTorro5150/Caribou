"""One-shot startup frame; runs as sonic, before FrameOS, never changes boot firmware."""
import argparse
import json
import os
from pathlib import Path
import struct
import subprocess
import time

IMAGE = Path('/srv/frameos/steve5150/app/steve5150/static/startup-splash.bgra')
SETTINGS = Path('/srv/frameos/state/steve5150/app/startup_splash.json')


def validate_screen(info, stride, size):
    v = struct.unpack_from('20I', info)
    if (tuple(v[:2]) != (1024,600) or v[2] != 1024 or not 600 <= v[3] <= 2400 or v[6] != 32
            or tuple(v[8:20]) != (16,8,0,8,8,0,0,8,0,24,8,0) or stride != 4096 or size != 1024*600*4
            or v[3] % 600 or v[4] != 0 or v[5] % 600 or v[5]+600 > v[3]):
        raise ValueError('unsupported_framebuffer_layout')
    return v[3]//600


def main(check=False):
    import fcntl
    if not check and subprocess.run(['systemctl','is-active','--quiet','frameos.service'], timeout=3).returncode == 0:
        raise ValueError('slideshow_already_running')
    data = IMAGE.read_bytes()
    with open('/dev/fb0', 'rb' if check else 'r+b', buffering=0) as fb:
        info = bytearray(160)
        fcntl.ioctl(fb.fileno(), 0x4600, info, True)
        stride = int(Path('/sys/class/graphics/fb0/stride').read_text())
        pages = validate_screen(info, stride, len(data))
        if check:
            print('PASS: splash asset and framebuffer layout verified; no display writes')
            return
        try:
            setting = json.loads(SETTINGS.read_text())
            if type(setting.get('enabled')) is not bool:
                raise ValueError('invalid_splash_setting')
            if not setting['enabled']:
                return
        except FileNotFoundError:
            pass
        # This service is ordered before FrameOS. Fill both pages so the current
        # hardware pan offset cannot leave the previous console frame visible.
        for page in range(pages):
            fb.seek(page*len(data))
            view = memoryview(data)
            while view:
                count = fb.write(view)
                if not count:
                    raise OSError('short_framebuffer_write')
                view = view[count:]
        time.sleep(2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    main(args.check)
