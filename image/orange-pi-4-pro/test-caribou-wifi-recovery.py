"""Exercise Caribou's Wi-Fi keyfile recovery without touching NetworkManager."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock
import json
import runpy
import subprocess
import sys

PROFILE = Path(__file__).resolve().parent
SOURCE = PROFILE.parents[1]
OLD = "11111111-2222-4333-8444-555555555555"
OTHER = "11111111-2222-4333-8444-666666666666"


def load_worker():
    additions = {"fcntl": SimpleNamespace()} if sys.platform == "win32" else {}
    with mock.patch.dict(sys.modules, additions):
        with mock.patch.object(sys, "path", [str(SOURCE / "network-recovery"), *sys.path]):
            module = runpy.run_path(str(PROFILE / "caribou-wifi-recovery.py"))
    return module["capture"].__globals__


def keyfile(identifier, ssid, mode="infrastructure"):
    return (f"[connection]\nid=Wi-Fi\nuuid={identifier}\ntype=wifi\ninterface-name=wlan0\n"
            f"[wifi]\nmode={mode}\nssid={ssid}\n[wifi-security]\nkey-mgmt=wpa-psk\n"
            "psk=synthetic-only\n[ipv4]\nmethod=auto\n").encode()


class WifiRecovery(TestCase):
    def setUp(self):
        self.worker = load_worker()
        temporary = self.enterContext(TemporaryDirectory())
        root = Path(temporary)
        self.profiles = root / "system-connections"
        self.profiles.mkdir()
        for name, data in (("old", keyfile(OLD, "Known Good")), ("other", keyfile(OTHER, "Different"))):
            (self.profiles / f"{name}.nmconnection").write_bytes(data)
        self.active = OLD
        self.fail_new = False
        self.worker.update(
            STATE=root, BASELINE=root / "known-good.json", JOURNAL=root / "attempt.json", PROFILES=self.profiles,
            read_file=lambda path, *args, **kwargs: (path.read_bytes(), None), safe_parents=lambda *args: None,
            atomic=lambda path, data, *args, **kwargs: path.write_bytes(data),
            os=SimpleNamespace(open=lambda *args: 0, fsync=lambda *args: None, close=lambda *args: None,
                               O_RDONLY=0, O_DIRECTORY=0, O_NOFOLLOW=0),
            active_wifi=lambda **kwargs: self.active, nm=self.nm,
        )

    def nm(self, *arguments, **kwargs):
        if "up" in arguments:
            identifier = arguments[arguments.index("uuid") + 1]
            if self.fail_new and identifier != OTHER:
                raise subprocess.CalledProcessError(1, "synthetic connection failure")
            self.active = identifier
        elif "delete" in arguments:
            self.active = None

    def test_only_persistent_wifi_client_can_be_saved(self):
        parse = self.worker["profile"]
        self.assertEqual(parse(keyfile(OLD, "Known Good"))["connection"]["uuid"], OLD)
        for unsupported in (keyfile(OLD, "Hotspot", "ap"),
                            keyfile(OLD, "Managed").replace(b"psk=synthetic-only", b"psk-flags=1")):
            with self.assertRaises(ValueError):
                parse(unsupported)

    def test_save_and_restore_leaves_other_connections_intact(self):
        self.worker["capture"]()
        self.active = OTHER
        self.worker["restore"]()
        restored = self.worker["candidate_path"](self.active)
        self.assertTrue(restored.is_file())
        self.assertEqual(self.worker["profile"](restored.read_bytes())["wifi"]["ssid"], "Known Good")
        self.assertEqual((self.profiles / "other.nmconnection").read_bytes(), keyfile(OTHER, "Different"))
        self.assertFalse(self.worker["JOURNAL"].exists())

    def test_failed_restore_rolls_back_and_boot_clears_interrupted_stage(self):
        self.worker["capture"]()
        self.active = OTHER
        self.fail_new = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.worker["restore"]()
        self.assertEqual(self.active, OTHER)
        self.assertEqual(list(self.profiles.glob("caribou-recovered-*.nmconnection")), [])
        self.assertFalse(self.worker["JOURNAL"].exists())
        interrupted = str(self.worker["uuid4"]())
        pending = self.worker["candidate_path"](interrupted)
        pending.write_bytes(b"synthetic interrupted candidate")
        self.worker["JOURNAL"].write_text(json.dumps({"candidate": interrupted, "previous": OTHER}))
        self.worker["rollback"](boot=True)
        self.assertFalse(pending.exists())
        self.assertFalse(self.worker["JOURNAL"].exists())
