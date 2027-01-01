"""Read-only SD profile checks. Set CARIBOU_SEC06_IMAGE for a separate stock fixture."""
import mmap
import os
from pathlib import Path
import runpy
import struct
import tempfile
import unittest
from unittest.mock import ANY, patch


SOURCE = Path(__file__).resolve().parents[1]
PROFILE = SOURCE / "image/orange-pi-4-pro"
STAGE = runpy.run_path(str(PROFILE / "stage-emmc-sd.py"))
FIXTURE = (SOURCE.parent / "remediation/qualification06/hardware-test-only"
           / "Caribou-OrangePi4Pro-Beta-2.2-Beta1-Verified.img")
BASE = "boot/dtb-6.6.98-sun60iw2/allwinner/"
STOCK = BASE + "sun60i-a733-orangepi-4-pro.dtb"
SLOW = BASE + "sun60i-a733-orangepi-4-pro-emmc50.dtb"
ENV = "boot/orangepiEnv.txt"
EMMC = "/soc@3000000/sdmmc@4022000"


def records(blob):
    """Find each property by node and name, independently of the stage's pinned offsets."""
    magic, size, pos, strings = struct.unpack_from(">4I", blob)
    if magic != 0xd00dfeed or size != len(blob):
        raise ValueError("Bad FDT header")
    stack, props = [], {}
    while pos < size:
        token, = struct.unpack_from(">I", blob, pos)
        pos += 4
        if token == 1:  # FDT_BEGIN_NODE
            end = blob.index(0, pos)
            stack.append(blob[pos:end].decode())
            pos = (end + 4) & ~3
        elif token == 2:
            stack.pop()
        elif token == 3:
            length, name = struct.unpack_from(">II", blob, pos)
            name += strings
            key = ("/".join(stack), blob[name:blob.index(0, name)].decode())
            if key in props:
                raise ValueError(f"Duplicate property {key}")
            props[key] = (pos - 4, blob[pos + 8:pos + 8 + length])
            pos = (pos + 8 + length + 3) & ~3
        elif token == 4:
            continue
        elif token == 9 and not stack:
            return props
        else:
            raise ValueError("Unexpected FDT token")
    raise ValueError("Unterminated FDT")


class Partition(dict):
    content = dict.__getitem__


class Safety(unittest.TestCase):
    def test_reject_host_and_unknown_bytes(self):
        with self.assertRaisesRegex(ValueError, "Offline stage"):
            STAGE["install"](PROFILE)
        with self.assertRaisesRegex(ValueError, "Unknown vendor DTB"):
            STAGE["profile"](b"")

    def test_stage_before_boot_and_recovery_copies(self):
        build = (PROFILE / "build-factory-reset.sh").read_text(encoding="utf-8")
        stage = '"$profile/stage-emmc-sd.py" "$system"'
        self.assertEqual(build.count(stage), 1)
        for copy in ('cp -a -- "$system/boot/." "$boot/boot/"', 'cp --sparse=always -- system.ext4 "$pristine"'):
            self.assertLess(build.index(stage), build.index(copy))


class StockProfile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        image = Path(os.environ.get("CARIBOU_SEC06_IMAGE", FIXTURE))
        if "CARIBOU_SEC06_IMAGE" not in os.environ and not image.exists():
            raise unittest.SkipTest("Set CARIBOU_SEC06_IMAGE to the stock 2.2 Beta 1 image")
        verify = runpy.run_path(str(PROFILE / "verify-beta-image.py"))
        with image.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as raw:
            boot, system, _ = verify["partitions"](raw)
            for fs in (boot, system):
                fs.inventory()
            cls.copies = [Partition({p: fs.content(p) for p in (STOCK, ENV)}) for fs in (boot, system)]
            cls.script = boot.content("boot/boot.scr")
        cls.stock = cls.copies[0][STOCK]

    def test_only_emmc_clock_and_three_modes_change(self):
        original = records(self.stock)
        expected = bytearray(self.stock)
        offset, value = original[EMMC, "max-frequency"]
        self.assertEqual(value, struct.pack(">I", 200_000_000))
        struct.pack_into(">I", expected, offset + 12, 50_000_000)
        for name in ("mmc-ddr-1_8v", "mmc-hs200-1_8v", "mmc-hs400-1_8v"):
            offset, value = original[EMMC, name]
            self.assertEqual(value, b"")
            struct.pack_into(">III", expected, offset, 4, 4, 4)
        actual = STAGE["profile"](self.stock)
        self.assertEqual(actual, bytes(expected))  # Includes all SD, Wi-Fi, CQE and non-property bytes.
        self.assertEqual(len(records(actual)), len(original) - 3)

    def test_reject_drift_even_outside_emmc(self):
        for bad in (self.stock[:-1], self.stock[:-1] + bytes([self.stock[-1] ^ 1]),
                    STAGE["profile"](self.stock)):
            with self.assertRaisesRegex(ValueError, "Unknown vendor DTB"):
                STAGE["profile"](bad)

    def test_staged_selection_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stage-system"
            (root / BASE).mkdir(parents=True)
            for name, data in self.copies[0].items():
                (root / name).write_bytes(data)
            with patch.object(Path, "is_mount", return_value=True), \
                    patch.object(Path, "is_relative_to", return_value=True), \
                    patch.object(os, "fchmod", create=True) as chmod:
                STAGE["install"](root)
                with self.assertRaisesRegex(ValueError, "Unknown boot environment"):
                    STAGE["install"](root)
            chmod.assert_called_once_with(ANY, 0o644)
            self.assertEqual((root / SLOW).read_bytes(), STAGE["profile"](self.stock))
            self.assertEqual((root / STOCK).read_bytes(), self.stock)
            selected = STAGE["sd_environment"](self.copies[0][ENV])
            self.assertEqual((root / ENV).read_bytes(), selected)
            self.assertEqual(selected.replace(b"-emmc50.dtb", b".dtb"), self.copies[0][ENV])

    def test_unrecognized_environment_rejected_before_staging(self):
        for bad in (b"", self.copies[0][ENV] + b"extra=1\n", STAGE["sd_environment"](self.copies[0][ENV])):
            with self.assertRaisesRegex(ValueError, "Unknown boot environment"):
                STAGE["sd_environment"](bad)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stage-system"
            (root / BASE).mkdir(parents=True)
            (root / STOCK).write_bytes(self.stock)
            (root / ENV).write_bytes(b"unknown")
            with patch.object(Path, "is_mount", return_value=True), \
                    patch.object(Path, "is_relative_to", return_value=True), \
                    self.assertRaisesRegex(ValueError, "Unknown boot environment"):
                STAGE["install"](root)
            self.assertFalse((root / SLOW).exists())
            self.assertEqual((root / ENV).read_bytes(), b"unknown")

    def test_selection_and_rollback_on_both_copies(self):
        self.assertEqual(*self.copies)
        self.assertIn(b"dtb/${fdtfile}", self.script)
        files = [Partition(copy) for copy in self.copies]
        check = STAGE["check_image"]
        for fs in files:
            fs[SLOW] = STAGE["profile"](fs[STOCK])
        with self.assertRaisesRegex(ValueError, "Expected 50 MHz"):
            check(*files)
        for fs in files:
            fs[ENV] = STAGE["sd_environment"](fs[ENV])
        check(*files)
        stock = b"fdtfile=allwinner/sun60i-a733-orangepi-4-pro.dtb"
        slow = stock.replace(b".dtb", b"-emmc50.dtb")
        for i, fs in enumerate(files):
            self.assertEqual(fs[ENV].splitlines().count(slow), 1)
            self.assertEqual(fs[ENV].replace(slow, stock), self.copies[i][ENV])
            for key, wrong in ((SLOW, fs[STOCK]), (STOCK, fs[SLOW]), (ENV, fs[ENV].replace(slow, stock))):
                with self.subTest(partition=i, key=key), patch.dict(fs, {key: wrong}), self.assertRaises(ValueError):
                    check(*files)
            # Restoring the tested setting on both copies clears the rejection.
            check(*files)


if __name__ == "__main__":
    unittest.main()
