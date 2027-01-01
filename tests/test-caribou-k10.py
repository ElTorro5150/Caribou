"""K10 factory guard regression tests. No extraction of Linux paths on NTFS."""
from pathlib import Path
from types import SimpleNamespace
import runpy
import stat
import struct
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
PROFILE = SRC / "image/orange-pi-4-pro"
K = runpy.run_path(str(PROFILE / "stage-k10.py"))
M = runpy.run_path(str(PROFILE / "mimo/stage.py"))
C = runpy.run_path(str(PROFILE / "retire-cloud-kernel.py"))


class K10(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tar = K["payload"](SRC / "Inputs")["boot-modules.tar"]
        cls.all_files = dict(K["members"](cls.tar))
        cls.drivers = {p: b for p, b in cls.all_files.items() if p.startswith(K["BASE"])}

    def test_new_drivers(self):
        self.assertEqual(len(self.all_files), 337)
        self.assertEqual(sum(p.endswith(".ko") for p in self.drivers), 321)
        self.assertEqual(len([p for p in self.drivers if p.lower().endswith("/xt_dscp.ko")]), 2)
        for name, blob in self.drivers.items():
            if name.endswith(".ko"):
                self.assertIn(b"vermagic=" + K["NEW"].encode() + b" SMP preempt mod_unload aarch64\0", blob)
        M["check_replacements"](self.drivers.__getitem__)
        self.assertEqual(M["KERNEL"], K["NEW"])
        M["kernel_check"](lambda p: [self.all_files[p]])
        self.assertEqual(C["OUTPUT_FILES"], M["PINS"])
        self.assertNotEqual(C["BOARD_FILES"]["boot/uImage"], C["OUTPUT_FILES"]["boot/uImage"])
        self.assertEqual(C["OUTPUT_LINKS"]["boot/dtb"], C["LINKS"]["boot/dtb"])
        self.assertEqual(C["OUTPUT_LINKS"]["boot/uInitrd"], "uInitrd-" + K["NEW"])
        for p in M["FILES"]:
            if p.startswith(K["BASE"]):
                self.assertEqual(M["payload"]()["root/" + p], self.drivers[p])

    def test_archive_changed(self):
        for broken in (self.tar[:-1], self.tar + b"x", b""):
            with self.assertRaisesRegex(ValueError, "archive"):
                next(K["members"](broken))

    def test_changed_or_missing_module_on_either_root(self):
        def image(files):
            inode = struct.pack("<H", stat.S_IFREG | 0o644) + bytes(254)
            return SimpleNamespace(paths={n:n for n in files}, inode=lambda n: inode, chunks=lambda n: [files[n]])
        real = image(self.drivers)
        check = K["check_image"]
        check(real, real)
        for path in ("modules.dep", "updates/caribou/udl.ko", "updates/tun.ko", "updates/steveos/hid-multitouch.ko"):
            changed = dict(self.drivers)
            target = M["MODULES"] + path
            for data in (None, b"stale"):
                if data is None:
                    changed.pop(target)
                else:
                    changed[target] = data
                corrupt = image(changed)
                for a, b in ((corrupt, real), (real, corrupt)):
                    with self.assertRaises(ValueError):
                        check(a, b)
        with self.assertRaisesRegex(ValueError, "Stale"):
            check(real, image({**self.drivers, K["BASE"] + K["OLD"] + "/modules.dep": b""}))

    def test_no_live_or_host_write(self):
        for target in [Path("/"), PROFILE]:
            with self.assertRaises(ValueError):
                K["install"](target)
        with self.assertRaisesRegex(ValueError, "donor"):
            K["validate_donor"]({"foo": "unrelated"})

    def test_stale_receipt(self):
        with patch.object(Path, "read_bytes", return_value=b"{}"):
            with self.assertRaisesRegex(ValueError, "receipt"):
                K["receipt"]()

    def test_must_precede_boot_and_recovery_copy(self):
        text = (PROFILE / "build-factory-reset.sh").read_text(encoding="utf-8")
        pieces = ['retire-cloud-kernel.py" install', 'stage-k10.py" install', 'stage-emmc-sd.py"',
                  'cp -a -- "$system/boot/."', 'mimo/stage.py" install', 'stage-k10.py" rescue', 'pristine-root.img']
        self.assertEqual(sorted(pieces, key=text.index), pieces)
        self.assertIn('stage-k10.py"), "verify"', (PROFILE / "test-factory-reset.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

