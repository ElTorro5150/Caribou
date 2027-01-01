"""Offline regression check for the pre-FrameOS password screen."""

import os
from pathlib import Path
import runpy
import struct
import sys
from types import SimpleNamespace
from unittest.mock import patch

from PIL import ImageDraw, ImageFont


def ioctl(fd, request, data, mutate=True):
    number = request & 0xff
    if 0x40 <= number <= 0x7f:
        data[:] = struct.pack("6i", 0, 0, 4095, 0, 0, 0)
    elif fd == 1 and number == 0x22:
        data[0] = 3
    elif fd == 1 and number == 0x21:
        data[272 // 8] = 1


def main(source):
    if os.name == "nt":
        with patch.dict(sys.modules, {"fcntl": SimpleNamespace()}):
            module = runpy.run_path(source)
    else:
        module = runpy.run_path(source)
    screen = module["screen"]
    owner = screen.__globals__
    owner["fcntl"] = SimpleNamespace(ioctl=ioctl)
    clock = [1.0]
    owner["time"] = SimpleNamespace(monotonic=lambda: clock[0])

    keys = module["ConsoleKeys"]()
    assert list(keys.feed(b"aZ!\x7f\t\r\x03")) == ["a", "Z", "!", "delete", "tab", "enter", "cancel"]
    assert not list(keys.feed(b"\xc3"))
    assert list(keys.feed(b"\xa9")) == ["é"]
    assert not list(keys.feed(b"\x1b["))
    assert list(keys.feed(b"Dx\x1b[[A\x1b[Z")) == ["x", "tab"]
    assert not list(keys.feed(b"\x1b"))
    clock[0] += 1
    assert list(keys.feed(b"x")) == ["x"]

    mouse = module["MouseReports"](1)
    try:
        module["MouseReports"](2)
    except ValueError:
        pass
    else:
        raise AssertionError("A non-mouse input was accepted")
    assert mouse.feed(2, 0, 50) is None
    assert mouse.feed(2, 1, -6) is None
    assert mouse.feed(1, 272, 1) is None
    assert mouse.feed(0, 0, 0) == (50, -6, [True])
    for packet in ((0, 3, 0), (1, 272, 0), (0, 0, 0), (1, 272, 0), (0, 0, 0)):
        assert mouse.feed(*packet) is None

    touch = module["TouchReports"](1)
    tap_packets = ((3, 53, 300), (3, 54, 450), (1, 330, 1), (0, 0, 0), (1, 330, 0), (0, 0, 0))
    assert [report for packet in tap_packets if (report := touch.feed(*packet)) is not None] == [(93, 87)]

    displays, credentials = [], []
    owner["set_password"] = lambda password, confirm: credentials.append((password, confirm)) or True
    owner["FONT"] = "__test_font__"
    font = ImageFont.truetype

    def test_font(path, size, *args, **kwargs):
        if path == "__test_font__":
            return ImageFont.load_default(size)
        return font(path, size, *args, **kwargs)

    splash = {"draw": lambda fb, data, pages: displays.append((clock[0], data))}

    def interaction():
        clock[0] = 10
        yield "mouse", (1, 10, 5, [])
        yield "tick", None
        clock[0] = 14.99
        yield "tick", None
        clock[0] = 15.01
        yield "tick", None
        yield "key", "a"
        yield "key", "tab"
        yield "touch", (60, 540)
        yield "key", "delete"
        yield "mouse", (1, -590, 135, [True, False])
        yield "key", "enter"

    first_screen = []
    draw_text = ImageDraw.ImageDraw.text

    def record_text(draw, xy, text, *args, **kwargs):
        if not displays:
            first_screen.append(text)
        return draw_text(draw, xy, text, *args, **kwargs)

    with patch.object(ImageFont, "truetype", test_font), patch.object(ImageDraw.ImageDraw, "text", record_text):
        screen(None, interaction(), (128, 80), 512, 1, splash)
    assert "Create a password for the administrator account." in first_screen
    assert credentials == [("a", "a")]
    assert displays[0][1] != displays[1][1]
    assert displays[1][0] == 10 and displays[2] == (15.01, displays[0][1])
    assert displays[-1][1] == bytes(512 * 80)
    print("PASS: physical key decoding, touch release, mouse detection and dropped-report recovery")
    print("PASS: mixed-input password submission and five-second cursor hide")


if __name__ == "__main__":
    profile = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"
    main(profile / "steveos-owner-touch.py")
