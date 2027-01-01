"""Offline checks of exact display payload, black-box image verifier and kernel guard."""
import hashlib
from pathlib import Path
import runpy
import stat
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

PROFILE = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"
M = runpy.run_path(str(PROFILE / "mimo/stage.py"))


class MimoImage(unittest.TestCase):
    def setUp(self):
        data = M["payload"]()
        self.files = {name: ((PROFILE / Path(name).name).read_bytes().replace(b"\r\n", b"\n")
                            if row["helper"] else data["root/" + name])
                      for name, row in M["FILES"].items()}
        lib = M["MODULES"]
        self.files[lib + "modules.dep"] = b"updates/caribou/udl.ko: updates/caribou/drm_shmem_helper.ko\n"
        self.files[lib + "modules.dep"] += b"updates/steveos/hid-multitouch.ko:\nupdates/tun.ko:\n"
        self.files[lib + "modules.alias"] = b"alias usb:v17E9p*d*dc*dsc*dp*icFFisc00ip00in* udl\n"
        self.files["opt/steveos/frameos-smoke/scenes.json"] = b"settings-volume-key"
        self.files["usr/local/libexec/steveos-menu-power.py"] = (PROFILE/"steveos-menu-power.py").read_bytes()

    def test_complete(self):
        M["check"](self.files.__getitem__)
        for rel, entry in M["FILES"].items():
            self.assertEqual(entry["mode"], 0o755 if rel.endswith("/steve-hdmi-power") else 0o644)
        self.assertTrue(self.files["usr/local/libexec/steve-hdmi-power"].startswith(b"#!/usr/bin/python3 -IB\n"))

    def test_puck_round_trip(self):
        host = M["payload"]()
        with TemporaryDirectory() as tmp:
            # Match the builder's host-to-guest transfer layout.
            folder = Path(tmp) / "mimo"
            for name, data in host.items():
                file = folder / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(data)
            guest = runpy.run_path(str(folder / "stage.py"))
            self.assertEqual(guest["payload"](), host)
            for path in M["PUCK_FILES"]:
                with self.subTest(path=path):
                    data = (PROFILE / Path(path).name).read_bytes().replace(b"\r\n", b"\n")
                    self.assertEqual(host["root/" + path], data)
                    with patch.dict(M["FILES"], {path: {}}), self.assertRaises(ValueError):
                        M["payload"]()
                    packed = folder / "root" / path
                    packed.write_bytes(b"corrupt")
                    with self.assertRaises(ValueError):
                        guest["payload"]()
                    packed.write_bytes(data)
            (folder.parent / M["PUCK"]).write_bytes(self.files[M["PUCK_UNIT"]])
            with self.assertRaisesRegex(ValueError, "duplicate"):
                guest["payload"]()

    def test_puck_service(self):
        unit = self.files[M["PUCK_UNIT"]].decode("utf-8").splitlines()
        self.assertIn("WantedBy=multi-user.target", unit)
        self.assertIn("ExecStart=/usr/bin/python3 -I -B /usr/local/libexec/caribou-puck.py", unit)
        self.assertIn("DevicePolicy=closed", unit)
        self.assertIn("RestrictAddressFamilies=AF_UNIX", unit)
        self.assertIn("ReadWritePaths=/run/steveos-wifi-picker", unit)
        self.assertIn("systemd-tmpfiles-setup.service", " ".join(s[6:] for s in unit if s.startswith("After=")))
        tmpfiles = self.files["etc/tmpfiles.d/caribou-audio.conf"].splitlines()
        self.assertIn(b"d /run/steveos-wifi-picker 0700 root root -", tmpfiles)
        self.assertIn(b"d /var/lib/caribou-audio 0755 root root -", tmpfiles)
        self.assertIn(b"ReadWritePaths=/var/lib/caribou-audio", self.files[M["PUCK_CONFIG"][1]].splitlines())
        # No access to microphone or speaker PCM streams.
        allowed = {"char-input r", "/dev/char/29:0 rw"}
        allowed.update(f"/dev/char/116:{i*32} rw" for i in range(4))
        self.assertEqual({s.split("=", 1)[1] for s in unit if s.startswith("DeviceAllow=")}, allowed)

    def test_puck_normal_boot_and_recovery(self):
        verifier = runpy.run_path(str(PROFILE / "verify-beta-image.py"))
        link = M["PUCK_LINK"]
        target = ("../" + M["PUCK"]).encode("ascii")
        inode = bytearray(256)
        struct.pack_into("<HHI", inode, 0, stat.S_IFLNK | 0o777, 0, len(target))
        inode[40:40+len(target)] = target
        system = SimpleNamespace(paths={link: 42}, inode=lambda n: inode, content=self.files.__getitem__)
        copies = {p: self.files[p] for p in M["PUCK_FILES"] if p != M["PUCK_UNIT"]}
        helper = bytearray(256)
        struct.pack_into("<H", helper, 0, stat.S_IFREG | 0o644)
        rescue = SimpleNamespace(paths=dict.fromkeys(copies, 44), inode=lambda n: helper,
                                 content=copies.__getitem__)

        def check():
            verifier["check_puck"](system, rescue, M)

        check()
        error = verifier["VerificationError"]
        for fs in system, rescue:
            for path in M["AUDIO_STATE"]:
                with patch.dict(fs.paths, {path: 9}), self.assertRaises(error):
                    check()
        for path in link, M["PUCK_UNIT"]:
            with patch.dict(rescue.paths, {path: 9}), self.assertRaises(error):
                check()
        for path in copies:
            with patch.dict(copies, {path: b"wrong"}), self.assertRaises(error):
                check()
        with patch.dict(system.paths, clear=True), self.assertRaises(error):
            check()
        helper[2] = 1
        with self.assertRaises(error):
            check()
        helper[2] = 0
        inode[40] = ord("/")
        with self.assertRaises(error):
            check()

    def test_tampering(self):
        for name in self.files:
            with self.subTest(name=name):
                with patch.dict(self.files, {name: b"corrupt"}):
                    with self.assertRaises(ValueError):
                        M["check"](self.files.__getitem__)

    def test_recovery_drivers(self):
        M["check_replacements"](self.files.__getitem__)
        self.assertEqual(set(M["REPLACEMENTS"]), {"updates/tun.ko", "updates/steveos/hid-multitouch.ko"})
        for driver, previous in M["REPLACEMENTS"].items():
            path = M["MODULES"] + driver
            with self.subTest(driver=driver), patch.dict(M["FILES"][path], {"sha256": previous}):
                with self.assertRaises(ValueError):
                    M["check_replacements"](self.files.__getitem__)
                with self.assertRaises(ValueError):
                    M["payload"]()
            with patch.dict(self.files, {path: b"wrong"}):
                with self.assertRaises(ValueError):
                    M["check_replacements"](self.files.__getitem__)

    def test_kernel(self):
        with self.assertRaises(ValueError):
            M["kernel_check"](lambda _: [b"unrelated build"])
        with patch.dict(M["PINS"], {"example": hashlib.sha256(b"12345").hexdigest()}, clear=True):
            M["kernel_check"](lambda _: [b"12", b"345"])

    def test_not_live(self):
        with self.assertRaises(ValueError):
            M["stage"](Path("/"))

    def test_driver_paths(self):
        for mod in M["DRIVERS"]:
            blob = self.files[M["MODULES"] + "updates/caribou/" + mod]
            self.assertEqual(blob[:4], b"\x7fELF")
            self.assertEqual(int.from_bytes(blob[18:20], "little"), 183)
            self.assertIn(b"vermagic=" + M["KERNEL"].encode(), blob)


if __name__ == "__main__":
    unittest.main()
