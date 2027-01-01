"""Exercise the capture switch offline, with a simulated ALSA control."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

api = runpy.run_path(str(Path(__file__).with_name("caribou-puck-mic.py")))
get = api["get_mic_muted"]
set_mute = api["set_mic_muted"]


class MicTest(unittest.TestCase):
    def setUp(self):
        self.current = 1
        self.lib = Mock()
        self.lib.snd_ctl_open.return_value = 0
        self.lib.snd_ctl_elem_info_malloc.return_value = 0
        self.lib.snd_ctl_elem_value_malloc.return_value = 0
        self.lib.snd_ctl_elem_info.return_value = 0
        self.lib.snd_ctl_elem_info_get_type.return_value = 1
        self.lib.snd_ctl_elem_info_get_count.return_value = 1
        self.lib.snd_ctl_elem_read.return_value = 0
        self.lib.snd_ctl_elem_value_get_boolean.side_effect = lambda *_: self.current

        def write(*_):
            self.current = self.lib.snd_ctl_elem_value_set_boolean.call_args.args[2]
            return 1

        self.lib.snd_ctl_elem_write.side_effect = write
        self.load = self.start_patch(patch("ctypes.CDLL", return_value=self.lib))
        self.identity = self.start_patch(patch.dict(get.__globals__, _identity=Mock(return_value=("puck", 123))))["_identity"]

    def start_patch(self, item):
        self.addCleanup(item.stop)
        return item.start()

    def test_read_is_non_mutating(self):
        self.assertIs(get(2), False)
        self.lib.snd_ctl_elem_write.assert_not_called()
        self.assertEqual(self.lib.snd_ctl_open.call_args.args[1], b"hw:2")
        for kind in ("info", "value"):
            prefix = f"snd_ctl_elem_{kind}"
            self.assertEqual(getattr(self.lib, prefix + "_set_name").call_args.args[1], b"Mic Capture Switch")
            self.assertEqual(getattr(self.lib, prefix + "_set_index").call_args.args[1], 0)
            self.assertEqual(getattr(self.lib, prefix + "_set_interface").call_args.args[1], 2)
            getattr(self.lib, prefix + "_free").assert_called_once()
        self.lib.snd_ctl_close.assert_called_once()

    def test_round_trip(self):
        self.assertIs(set_mute(2, True), True)
        self.assertEqual(self.current, 0)
        self.assertEqual(self.lib.snd_ctl_open.call_count, 2)
        self.assertIs(set_mute(2, True), True)
        self.lib.snd_ctl_elem_write.assert_called_once()
        self.assertIs(set_mute(2, False), False)
        self.assertEqual(self.current, 1)
        self.assertEqual(self.lib.snd_ctl_elem_write.call_count, 2)

    def test_no_truthy_values(self):
        for val in (0, 1, None, "False"):
            with self.assertRaises(ValueError):
                set_mute(2, val)
        self.load.assert_not_called()

    def test_switch_missing_or_unsupported(self):
        for fn, bad in (("info", -2), ("info_get_count", 2), ("info_get_type", 3), ("read", -19)):
            with self.subTest(fn=fn), patch.object(self.lib, "snd_ctl_elem_" + fn, return_value=bad):
                with self.assertRaises(OSError):
                    set_mute(2, True)
        self.lib.snd_ctl_elem_write.assert_not_called()
        self.assertEqual(self.lib.snd_ctl_close.call_count, 4)

    def test_fail_closed_when_removed(self):
        self.identity.side_effect = ["puck", "replaced"]
        with self.assertRaises(OSError):
            set_mute(2, True)
        self.lib.snd_ctl_elem_write.assert_not_called()
        self.identity.side_effect = ["puck", "puck", OSError("disconnected")]
        with self.assertRaises(OSError):
            set_mute(2, True)

    def test_failed_write(self):
        self.lib.snd_ctl_elem_write.side_effect = lambda *_: -13
        with self.assertRaises(OSError):
            set_mute(2, True)
        self.lib.snd_ctl_close.assert_called_once()

    def test_discard_optimistic_state(self):
        self.lib.snd_ctl_elem_write.side_effect = lambda *_: 1
        with self.assertRaises(OSError):
            set_mute(2, True)
        self.assertIs(get(2), False)


class IdentityTest(unittest.TestCase):
    def test_bad_card(self):
        with patch("ctypes.CDLL") as lib:
            for card in (-1, 32, True, "2", "../2", None):
                with self.assertRaises(ValueError):
                    get(card)
            lib.assert_not_called()

    def test_wrong_device(self):
        with patch.object(Path, "resolve", return_value=Path("card2")), patch.object(Path, "stat") as st, \
                patch.object(Path, "read_text") as read, patch("ctypes.CDLL") as lib:
            st.return_value.st_ino = 11
            for card_id, usb in (("HDMI", "1234:5684"), ("P10S", "0000:0001")):
                read.side_effect = [card_id, usb]
                with self.assertRaises(OSError):
                    set_mute(2, False)
            lib.assert_not_called()
            read.side_effect = ["P10S\n", "1234:5684\n"]
            self.assertEqual(api["_identity"](2), (Path("card2"), 11))


if __name__ == "__main__":
    unittest.main()
