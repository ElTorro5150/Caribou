"""Exercise the puck HUD without a real framebuffer or microphone."""
import json
from pathlib import Path
import runpy
import stat
import struct
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

api = runpy.run_path(str(Path(__file__).with_name("caribou-volume-overlay.py")))
Overlay = api["Overlay"]
render = api["_render"]
namespace = render.__globals__


class HUDTest(unittest.TestCase):
    def test_guard_requires_awake_and_free_display(self):
        status = Mock()
        busy = Mock()
        with patch.dict(namespace, BUSY=[busy], STATUS=status):
            busy.stat.side_effect = FileNotFoundError
            for state in ({}, {"screenAwake": True}, {"applied": True, "screenAwake": False},
                          {"screenAwake": True, "applied": True, "localRecoveryActive": True}):
                status.read_bytes.return_value = json.dumps(state)
                self.assertFalse(api["_awake"]())
            status.read_bytes.return_value = '{"screenAwake":true,"applied":true}'
            self.assertTrue(api["_awake"]())
            busy.stat.side_effect = None
            self.assertFalse(api["_awake"]())

    def test_qualified_fb_mode(self):
        layout = [1280, 800, 1280, 800, 0, 0, 32, 0, 16, 8, 0, 8, 8, 0, 0, 8, 0, 0, 0, 0]
        fcntl = Mock()
        fcntl.ioctl.side_effect = lambda fd, request, data, mutate: struct.pack_into("20I", data, 0, *layout)
        device = Mock()
        device.fstat.return_value.st_mode = stat.S_IFCHR
        device.major.return_value = 29
        device.minor.return_value = 0
        sysfs = {"dev": Mock(), "name": Mock(), "stride": Mock()}
        for key, val in zip(sysfs, ["29:0", "udldrmfb", "5120"]):
            sysfs[key].read_text.return_value = val

        class Graphics:
            def __truediv__(self, key):
                return sysfs[key]

        with patch.dict(sys.modules, fcntl=fcntl), patch.dict(namespace, os=device, FB=Graphics()):
            api["_check_display"](7)
            for index in [0, 1, 2, 3, 4, 5, 6, 8]:
                layout[index] += 1
                with self.assertRaises(OSError):
                    api["_check_display"](7)
                layout[index] -= 1
            sysfs["name"].read_text.return_value = "anotherfb"
            with self.assertRaises(OSError):
                api["_check_display"](7)

    def test_geometry_and_levels(self):
        rows = render(35, False, None, "volume")
        self.assertEqual(len(rows), api["HEIGHT"])
        for offset, pixels in rows:
            y, x = divmod(offset, api["STRIDE"])
            self.assertTrue(0 <= y < 800 and x >= 0 and x+len(pixels) <= api["STRIDE"])
        self.assertEqual(rows[63][1][86*4:382*4].count(bytes((*reversed(api["SKY"]), 255))), 104)
        self.assertEqual(render(0, False, None, "volume"), render(-1, False, None, "volume"))
        self.assertEqual(render(100, False, None, "volume"), render(105, False, None, "volume"))
        muted = render(35, True, None, "speaker")
        self.assertNotEqual(rows, muted)
        self.assertEqual(muted[63][1][86*4:382*4].count(bytes((*reversed(api["AMBER"]), 255))), 0)
        self.assertEqual(len({tuple(render(0, False, flag, "mic")) for flag in (True, False, None)}), 3)

    def test_preserve_redraw(self):
        device = FakeFB()
        saved = {}
        with patch.dict(namespace, os=device):
            api["_paint"](3, saved, [(0, b"345"), (3, b"456")])
            device.data[0:3] = b"abc"
            api["_paint"](3, saved, [(0, b"678"), (3, b"789")])
            device.data[3:6] = b"def"
            api["_restore"](3, saved)
            self.assertEqual(device.data[0:6], b"abcdef")

    def test_nonblocking_coalesced_idle_expiry_and_sleep(self):
        device = FakeFB()
        visible = threading.Event()
        visible.set()
        # Hold the mode check to guarantee show() doesn't wait for the device.
        ready = threading.Event()
        with patch.dict(namespace, os=device, DURATION=.45, _awake=visible.is_set,
                        _check_display=lambda fd: ready.wait(2)):
            hud = Overlay()
            try:
                hud.show(10, False, None)
                for volume in range(11, 75):
                    hud.show(volume, False, False)
                self.assertEqual(device.count, 0)
                ready.set()
                self.assertTrue(device.paint_done.wait(.4))
                for offset, pixels in render(74, False, False, "volume"):
                    self.assertEqual(device.data[offset:offset+len(pixels)], pixels)
                self.assertTrue(device.closed.wait(.8))
                self.assertEqual(device.data, device.blank)
                count = device.reads
                time.sleep(.16)
                self.assertEqual(device.reads, count)
                device.paint_done.clear()
                device.closed.clear()
                hud.show(12, False, True, "mic")
                self.assertTrue(device.paint_done.wait(.3))
                visible.clear()
                self.assertTrue(device.closed.wait(.3))
                self.assertEqual(device.data, device.blank)
            finally:
                hud.close()
            self.assertFalse(hud.worker.is_alive())

    def test_close_while_visible(self):
        device = FakeFB()
        with patch.dict(namespace, os=device, _awake=lambda: True, _check_display=lambda fd: None):
            hud = Overlay()
            hud.show(44)
            self.assertTrue(device.paint_done.wait(.4))
            hud.close()
            self.assertFalse(hud.worker.is_alive())
            self.assertTrue(device.closed.is_set())
            self.assertEqual(device.data, device.blank)

    def test_hidden_event_does_not_open_framebuffer(self):
        device = FakeFB()
        blocked = threading.Event()

        def hidden():
            blocked.set()
            return True

        with patch.dict(namespace, os=device, _awake=lambda: True):
            hud = Overlay(hidden=hidden)
            hud.show(100)
            self.assertTrue(blocked.wait(.4))
            hud.close()
            device.open.assert_not_called()


class FakeFB:
    O_RDWR = O_CLOEXEC = O_NOFOLLOW = 0

    def __init__(self):
        self.blank = bytes(5120*800)
        self.data = bytearray(self.blank)
        self.paint_done = threading.Event()
        self.closed = threading.Event()
        self.count = self.reads = 0
        self.open = Mock(return_value=3)

    def pread(self, fd, n, offset):
        self.reads += 1
        return bytes(self.data[offset:offset+n])

    def pwrite(self, fd, data, offset):
        self.count += 1
        self.data[offset:offset+len(data)] = data
        if self.count % api["HEIGHT"] == 0:
            self.paint_done.set()
        return len(data)

    def close(self, fd):
        self.closed.set()


if __name__ == "__main__":
    unittest.main()
