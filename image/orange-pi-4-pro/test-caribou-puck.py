"""Puck event and persistence tests, no hardware access."""
from pathlib import Path
import os
import sys
import tempfile
import runpy
import unittest
from unittest.mock import Mock, patch

here = Path(__file__).resolve().parent
with patch.dict(sys.modules, {"fcntl": Mock()} if os.name == "nt" else {}):
    app = runpy.run_path(str(here / "caribou-puck.py"))
G = app["Gestures"]
C = app["Controls"]


class Wheel(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.keys = G(lambda k, v: self.events.append((k, v)))

    def press(self, t, seconds=0.001):
        self.keys.event(t, 1, 164, 1)
        self.keys.event(t+seconds, 1, 164, 0)

    def test_single(self):
        self.press(1)
        self.keys.advance(1.3)
        self.assertEqual([], self.events)
        self.keys.advance(1.6)
        self.assertEqual([("speaker", 0)], self.events)

    def test_two_physical_pulses(self):
        # Observed on the owner's puck, seconds relative to an arbitrary origin.
        self.press(81.702, .000939)
        self.press(82.038, .000920)
        self.keys.advance(84)
        self.assertEqual([("mic", 0)], self.events)

    def test_two_separate_presses(self):
        self.press(1)
        self.press(1.8)
        self.keys.advance(4)
        self.assertEqual([("speaker", 0)] * 2, self.events)

    def test_true_hold(self):
        self.keys.event(1., 1, 164, 1)
        self.keys.event(1.5, 1, 164, 2)
        self.keys.event(2.5, 1, 164, 0)
        self.keys.advance(5)
        self.assertEqual([("mic", 0)], self.events)

    def test_disconnect_without_release(self):
        self.keys.event(1, 1, 164, 1)
        self.keys.advance(15)
        self.keys.event(16, 1, 164, 0)
        self.assertEqual([], self.events)

    def test_repeat_and_other_keys(self):
        for t, code, val in [(0, 164, 0), (.1, 164, 2), (.2, 114, 2), (.3, 163, 1), (.4, 165, 1)]:
            self.keys.event(t, 1, code, val)
        self.keys.advance(3)
        self.assertEqual([], self.events)

    def test_wheel(self):
        for i in range(8):
            self.keys.event(1+i*.01, 1, 114, 1)
            self.keys.event(1+i*.01+.001, 1, 114, 0)
        self.keys.advance(1.12)
        self.keys.event(2, 1, 115, 1)
        self.keys.advance(3)
        self.assertEqual([("volume", -8), ("volume", 1)], self.events)

    def test_lost_sync(self):
        self.assertRaises(OSError, self.keys.event, 1, 0, 3, 0)


class ControlTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.marker = self.root / "puck-mic-muted"
        self.muted = False
        self.settings = {"volume": 35, "muted": False}
        def speaker(**kw):
            self.settings.update(**kw)
            return self.settings
        def switch(card, muted):
            self.assertEqual(card, 2)
            self.muted = muted
            return muted
        self.mic = {"set_mic_muted":switch, "get_mic_muted":lambda card:self.muted}
        self.ui = Mock()
        self.ctl = C(2, {"set_audio":speaker, "audio_status":lambda:self.settings}, self.mic, self.ui)
        mock = patch.dict(C.action.__globals__, {"AUDIO": self.root, "MARKER":self.marker,
                      "STATUS":self.root/"status", "LOCK":self.root/"lock","fcntl":Mock()})
        mock.start()
        self.addCleanup(mock.stop)

    def test_mute_restore(self):
        self.ctl.action("mic", 0)
        self.assertTrue(self.marker.is_file() and self.muted)
        self.muted = False  # USB replug
        self.ctl.refresh()
        self.assertTrue(self.muted)
        self.assertFalse(self.settings["muted"])
        self.ctl.action("mic", 0)
        self.assertFalse(self.marker.exists() or self.muted)

    def test_preexisting_mute(self):
        self.muted = True
        self.ctl.refresh()
        self.assertTrue(self.muted)

    def test_no_automatic_unmute(self):
        self.ctl.action("speaker", 0)
        self.ctl.action("volume", 500)
        self.assertEqual(self.settings, {"volume":100,"muted":True})
        self.ctl.action("volume", -200)
        self.assertEqual(self.settings, {"volume":0,"muted":True})
        self.assertFalse(self.muted)

    def test_mic_read_failure(self):
        self.mic["get_mic_muted"] = Mock(side_effect=OSError)
        self.ctl.action("mic", 0)
        self.ui.show.assert_called_once_with(35, False, None, "mic")

    def test_mute_is_fail_safe(self):
        self.mic["set_mic_muted"] = Mock(side_effect=OSError)
        self.ctl.action("mic", 0)
        self.assertTrue(self.marker.is_file())
        self.ui.show.assert_called_once_with(35, False, None, "mic")

    def test_unmute_write_failure(self):
        self.ctl.action("mic", 0)
        with patch.dict(C.action.__globals__, {"persist_mute": Mock(side_effect=OSError)}):
            self.ctl.action("mic", 0)
        self.assertTrue(self.muted and self.marker.exists())
        self.ui.show.assert_called_with(35, False, None, "mic")

    def test_volume_saves_while_muted(self):
        self.ctl.action("volume", 8)
        self.ctl.action("speaker", 0)
        self.ctl.action("volume", -2)
        self.ctl.action("speaker", 0)
        self.assertEqual(self.settings, {"volume":41,"muted":False})
        self.ui.show.assert_called_with(41,False,False,"speaker")


if __name__ == "__main__":
    unittest.main()
