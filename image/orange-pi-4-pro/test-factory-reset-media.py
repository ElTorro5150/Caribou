"""Offline checks for Orange Pi SD reset admission. No block devices are opened."""
import io
import json
from pathlib import Path, PurePosixPath
import runpy
import stat
import struct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


PROFILE = Path(__file__).parent
validate_layout = runpy.run_path(str(PROFILE / "factory-reset-media.py"))["validate_layout"]
builder = runpy.run_path(str(PROFILE / "factory-reset-layout.py"))
SECTOR = 512
PARTS = ((65536, 393216), (458752, 10477568), (10936320, 20971520))
END = 31907840  # First sector after recovery
CAPACITY = 63864569856 // SECTOR


def mbr(parts=PARTS, signature=0xA1B2C3D4):
    block = bytearray(SECTOR)
    struct.pack_into("<I", block, 440, signature)
    for n, (start, size) in enumerate(parts):
        struct.pack_into("<B3sB3sII", block, 446 + 16 * n, 0, b"\xfe\xff\xff", 0x83,
                         b"\xfe\xff\xff", start, size)
    block[510:] = b"\x55\xaa"
    return bytes(block)


class ResetMediaTests(unittest.TestCase):
    def test_offline_verifier_requires_private_admin_photo_directory(self):
        verifier = runpy.run_path(str(PROFILE / "verify-beta-image.py"))
        inode = bytearray(256)
        fs = SimpleNamespace(paths={"var/lib/steveos-frameos-smoke/assets": 12},
                             inode=lambda n: inode, content=lambda path: b"admin:x:1000:1000::/home/admin:/bin/bash\n")
        struct.pack_into("<HH", inode, 0, stat.S_IFDIR | 0o700, 1000)
        struct.pack_into("<H", inode, 24, 1000)
        verifier["check_photo_directory"](fs)
        for offset, value in ((0, stat.S_IFDIR | 0o755), (0, stat.S_IFLNK | 0o700),
                              (2, 0), (24, 0), (120, 1), (122, 1)):
            with self.subTest(offset=offset, value=value):
                previous = inode[:]
                struct.pack_into("<H", inode, offset, value)
                with self.assertRaises(verifier["VerificationError"]):
                    verifier["check_photo_directory"](fs)
                inode[:] = previous

    def test_builder_layout_and_mbr(self):
        # Sizes from the 192 MiB boot filesystem, Wizard root and 10 GiB recovery.
        geometry = builder["plan"]((192 << 20, 5398069248 - (32 << 20), 10 << 30))
        expected = tuple((start // SECTOR, size // SECTOR) for start, size in geometry)
        self.assertEqual(expected, PARTS)
        stock = mbr(((65536, 10477568),))
        assembled = builder["mbr"](stock, geometry, bytes(range(16)))
        self.assertEqual(validate_layout(expected, assembled, SECTOR, END, PARTS), 16336814080)

    def test_disk_signature_tracks_boot_uuid_and_preserves_boot_code(self):
        geometry = [(start * SECTOR, size * SECTOR) for start, size in PARTS]
        stock = bytearray(mbr(((65536, 10477568),)))
        stock[:440] = bytes(range(220)) * 2
        stock[444:446] = b"\x12\x34"
        boot_uuid = bytes(range(16))
        assemble_mbr = builder["mbr"]
        sector = assemble_mbr(stock, geometry, boot_uuid)
        self.assertEqual(sector, assemble_mbr(stock, geometry, boot_uuid))
        self.assertEqual(sector[:440], stock[:440])
        self.assertEqual(sector[444:446], stock[444:446])
        self.assertEqual(sector[446:], mbr()[446:])
        signature = sector[440:444]
        self.assertNotIn(signature, (bytes(4), b"\xff" * 4, stock[440:444]))
        self.assertNotEqual(signature, assemble_mbr(stock, geometry, boot_uuid[::-1])[440:444])
        # Even a coincidental collision with the source must yield a new ID.
        stock[440:444] = signature
        self.assertNotEqual(signature, assemble_mbr(stock, geometry, boot_uuid)[440:444])
        for invalid in (b"", bytes(16), boot_uuid[:-1]):
            with self.assertRaises(ValueError):
                assemble_mbr(stock, geometry, invalid)

    def test_trailing_space_is_optional(self):
        for capacity in (END, END + 1, 32010928128 // SECTOR, CAPACITY,
                         126437294080 // SECTOR, 64000000000 // SECTOR,
                         124999987, 256000000000 // SECTOR):
            with self.subTest(sectors=capacity):
                self.assertEqual(validate_layout(PARTS, mbr(), SECTOR, capacity, PARTS), END * SECTOR)

    def test_truncated_or_small_card(self):
        for capacity in (0, 15560867840 // SECTOR, 16000000000 // SECTOR, END - 1):
            with self.subTest(sectors=capacity):
                with self.assertRaises(ValueError):
                    validate_layout(PARTS, mbr(), SECTOR, capacity, PARTS)

    def test_wrong_logical_sector(self):
        for sector in (0, 256, 4096):
            with self.subTest(sector=sector):
                with self.assertRaises(ValueError):
                    validate_layout(PARTS, mbr(), sector, CAPACITY, PARTS)

    def test_invalid_mbr(self):
        valid = mbr()
        for invalid in (b"", valid[:-1], valid[:510] + b"\0\0", mbr(signature=0)):
            with self.assertRaises(ValueError):
                validate_layout(PARTS, invalid, SECTOR, CAPACITY, PARTS)
        for n in range(3):
            with self.subTest(partition=n + 1):
                invalid = bytearray(valid)
                invalid[446 + n * 16 + 4] = 0xEE
                with self.assertRaises(ValueError):
                    validate_layout(PARTS, bytes(invalid), SECTOR, CAPACITY, PARTS)

    def test_partition_drift_in_either_or_both_views(self):
        changed = [PARTS[:2], PARTS + ((END, 2048),), (PARTS[1], PARTS[0], PARTS[2])]
        for i, (start, size) in enumerate(PARTS):
            for altered in ((start - 1, size), (start + 1, size), (start, size - 1), (start, size + 1)):
                changed.append(PARTS[:i] + (altered,) + PARTS[i + 1:])
        for parts in changed:
            # A stale kernel view and a matching pair of altered layouts must both fail.
            for disk, kernel in ((parts, PARTS), (PARTS, parts), (parts, parts)):
                with self.subTest(disk=disk, kernel=kernel):
                    with self.assertRaises(ValueError):
                        validate_layout(PARTS, mbr(disk), SECTOR, CAPACITY, kernel)


class ResetGateTests(unittest.TestCase):
    """Run both production gates and the actual media helper against an in-memory SD slot."""

    def setUp(self):
        card = "/sys/class/block/mmcblk1"
        self.card = card
        self.files = {card + "/device/type": "SD", card + "/dev": "179:0",
                      card + "/queue/logical_block_size": "512", card + "/size": str(END + 7),
                      "/proc/cmdline": "root=PARTUUID=a1b2c3d4-03 steveos.factory_reset=1"}
        self.links = {}
        self.disk = mbr()
        self.profile = json.dumps(PARTS).encode()
        self.profile_stat = SimpleNamespace(st_mode=stat.S_IFREG | 0o444, st_uid=0, st_nlink=1,
                                            st_size=len(self.profile))
        self.root = 2
        self.recovery = 3
        labels = ["STEVE_BOOT", "STEVE_SYSTEM", "STEVE_RECOVERY"]
        self.parts = []
        for n, (start, size) in enumerate(PARTS, 1):
            name = f"mmcblk1p{n}"
            part = f"{card}/{name}"
            self.files.update({part + "/partition": str(n), part + "/start": str(start),
                               part + "/size": str(size)})
            self.links[f"/sys/dev/block/179:{n}"] = part
            self.links[f"/dev/disk/by-partuuid/a1b2c3d4-0{n}"] = "/dev/" + name
            self.parts.append(dict(name=name, type="part", fstype="ext4", label=labels[n - 1]))

        slot = self

        class FakePath(PurePosixPath):
            def read_text(self):
                return slot.files[str(self)]

            def read_bytes(self):
                slot.assertEqual(str(self), "/sys/firmware/devicetree/base/compatible")
                return b"xunlong,orangepi-4-pro\0"

            def resolve(self, strict):
                return FakePath(slot.links.get(str(self), self))

            def iterdir(self):
                slot.assertEqual(str(self), card)
                return (self / p["name"] for p in slot.parts)

            def is_file(self):
                return str(self) in slot.files

            def is_mount(self):
                return str(self) == "/run/steve-factory/boot"

            def stat(self):
                if self.parent == FakePath("/dev"):
                    number = 0 if self.name == "mmcblk1" else int(self.name[-1])
                    return SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=number)
                return SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0,
                                       st_dev=slot.root if str(self) == "/" else 1)
            lstat = stat

        def lsblk(args, **kwargs):
            self.assertEqual((args[0], args[-1]), ("/usr/bin/lsblk", "/dev/mmcblk1"))
            disk = dict(name="mmcblk1", type="disk", pttype="dos", children=self.parts)
            return json.dumps({"blockdevices": [disk]})

        def open_readonly(path, flags):
            self.assertEqual(flags, 3)
            return {"mmcblk1": 8, "sd-layout.json": 9}[path.name]

        fake_os = SimpleNamespace(
            O_RDONLY=0, O_NONBLOCK=1, O_NOFOLLOW=2, open=open_readonly, close=lambda fd: None,
            fstat=lambda fd: {8: FakePath("/dev/mmcblk1").stat(), 9: self.profile_stat}[fd],
            fdopen=lambda fd, mode: io.BytesIO({9: self.profile}[fd]),
            pread=lambda fd, size, offset: {(8, 512, 0): self.disk}[fd, size, offset],
            major=lambda n: 179, minor=lambda n: n, geteuid=lambda: 0,
            stat=lambda path: SimpleNamespace(st_dev=self.recovery))
        media = runpy.run_path(str(PROFILE / "factory-reset-media.py"))
        media["verify_device"].__globals__["os"] = fake_os

        def load_media(path):
            self.assertEqual(Path(path), PROFILE / "factory-reset-media.py")
            return media

        request = runpy.run_path(str(PROFILE / "factory-reset-request.py"))
        with patch.dict(sys.modules, fcntl=SimpleNamespace()):
            recovery = runpy.run_path(str(PROFILE / "factory-reset-recovery.py"))
        self.request = request["verified_boot_directory"]
        self.identify = recovery["identify_card"]
        self.request.__globals__.update(CARD=FakePath(request["CARD"].as_posix()),
                                        BOOT=FakePath(request["BOOT"].as_posix()))
        for gate in (self.request, self.identify):
            gate.__globals__.update(Path=FakePath, os=fake_os, runpy=SimpleNamespace(run_path=load_media),
                                    subprocess=SimpleNamespace(check_output=lsblk))

    def reject_both(self):
        for gate in (self.request, self.identify):
            with self.subTest(entry=gate.__name__), self.assertRaises(ValueError):
                gate()

    def test_recovery_uses_assembled_disk_signature(self):
        geometry = [(start * SECTOR, size * SECTOR) for start, size in PARTS]
        self.disk = builder["mbr"](mbr(((65536, 10477568),)), geometry, bytes(range(16)))
        with self.assertRaises(ValueError):
            self.identify()  # Stale recovery PARTUUID from the previous build
        signature = self.disk[440:444][::-1].hex()
        self.files["/proc/cmdline"] = f"root=PARTUUID={signature}-03 steveos.factory_reset=1"
        self.links = {path.replace("a1b2c3d4", signature): target for path, target in self.links.items()}
        self.assertEqual(str(self.request()), "/run/steve-factory/boot/boot")
        self.assertEqual([p.device for p in self.identify()], [1, 2, 3])

    def test_both_accept_unlisted_capacity_and_exact_fit(self):
        for sectors in (END, END + 7, 124999987):
            self.files[self.card + "/size"] = str(sectors)
            self.assertEqual(str(self.request()), "/run/steve-factory/boot/boot")
            self.assertEqual([p.device for p in self.identify()], [1, 2, 3])

    def test_both_require_sd_identity_and_intact_geometry(self):
        for field, bad in (("device/type", "MMC"), ("dev", "179:8"), ("size", str(END - 1)),
                           ("mmcblk1p2/start", "1"), ("mmcblk1p3/size", "1")):
            with self.subTest(field=field), patch.dict(self.files, {self.card + "/" + field: bad}):
                self.reject_both()
        self.disk = mbr(PARTS + ((END, 1),))
        self.reject_both()

    def test_both_require_a_trusted_profile(self):
        for field, value in (("st_mode", stat.S_IFREG | 0o644), ("st_uid", 1000), ("st_nlink", 2)):
            with self.subTest(field=field), patch.object(self.profile_stat, field, value):
                self.reject_both()
        for profile in (b"{}", b"[", json.dumps(PARTS[:2]).encode()):
            self.profile = profile
            self.reject_both()

        # Misaligned overlap must fail even if both device views agree with a damaged profile.
        overlap = (PARTS[0], (PARTS[1][0] - 1, PARTS[1][1]), PARTS[2])
        self.profile = json.dumps(overlap).encode()
        self.disk = mbr(overlap)
        self.files[self.card + "/mmcblk1p2/start"] = str(overlap[1][0])
        self.reject_both()

    def test_booted_device_and_recovery_identity(self):
        self.root = 1
        self.recovery = 2
        self.reject_both()
        self.recovery = 3
        self.disk = mbr(signature=0x11223344)
        with self.assertRaises(ValueError):
            self.identify()
        self.disk = mbr()
        self.links["/dev/disk/by-partuuid/a1b2c3d4-02"] = "/dev/mmcblk0p2"
        with self.assertRaises(ValueError):
            self.identify()


if __name__ == "__main__":
    unittest.main()
