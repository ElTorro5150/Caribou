"""Offline owner-profile tests. Optional argument is a directory with the two
existing eMMC controller files for testing the exact integration and entry points.
The default tests require no board files or system devices.
"""
import io
import json
from pathlib import Path, PurePosixPath
import runpy
import stat
import sys
from types import SimpleNamespace
from unittest.mock import patch

HOOK = runpy.run_path(str(Path(__file__).with_name("emmc-backup-recovery-hook.py")))
UUID = "abcdefff-aabb-48ab-9abc-112233445566"
SECTORS = [(65536, 393216), (458752, 10477568), (10936320, 20971520), (31907840, 83886080)]
LABELS = ["CARIBOU_BOOT", "CARIBOU_SYSTEM", "CARIBOU_RECOVERY", "CARIBOU_BACKUP"]


def fixture(namespace, cid):
    # Simulate block devices, procfs, sysfs, udev links, lsblk and blkid in memory.
    parent = "/sys/class/block/mmcblk0"
    files = {parent+"/device/type": "MMC", parent+"/size": "122224640",
             parent+"/queue/logical_block_size": "512",
             "/proc/cmdline": "root=PARTUUID=a1b2c3d4-03 steveos.factory_reset=1"}
    if cid is not None:
        files[parent+"/device/cid"] = cid
    state = SimpleNamespace(files=files, parts=[1, 2, 3, 4], links={}, mbr=bytearray(512),
                            probe=dict(PART_ENTRY_SCHEME="dos", PART_ENTRY_UUID="a1b2c3d4-04",
                                       LABEL=LABELS[-1], UUID=UUID, TYPE="ext4"))
    state.mbr[440:444] = bytes.fromhex("d4c3b2a1")
    state.mbr[510:] = b"\x55\xaa"
    for n, (start, size) in enumerate(SECTORS, 1):
        root = parent + "/mmcblk0p" + str(n)
        files.update({root+"/partition": str(n), root+"/size": str(size),
                      root+"/start": str(start), root+"/dev": f"179:{n}"})
        state.links[f"/dev/disk/by-partuuid/a1b2c3d4-0{n}"] = f"/dev/mmcblk0p{n}"
        state.links[f"/sys/dev/block/179:{n}"] = root
        pos = 446 + (n - 1)*16
        state.mbr[pos+4] = 0x83
        state.mbr[pos+8:pos+16] = start.to_bytes(4, "little") + size.to_bytes(4, "little")

    class Fake(PurePosixPath):
        def resolve(self, strict):
            return Fake(state.links.get(str(self), self))

        def iterdir(self):
            assert str(self) == parent
            return (self / f"mmcblk0p{n}" for n in state.parts)

        def read_text(self):
            return files[str(self)]

        def read_bytes(self):
            assert self.name == "compatible"
            return b"xunlong,orangepi-4-pro\0"

        def is_file(self):
            return self.name == "partition"

        def is_mount(self):
            return str(self) == "/run/steve-factory/boot"

        def is_symlink(self):
            return False

        def is_block_device(self):
            return self.parent == Fake("/dev")

        def open(self, mode, buffering):
            assert str(self) == "/dev/mmcblk0" and mode == "rb" and buffering == 0
            return io.BytesIO(state.mbr)

        def stat(self):
            if self.is_block_device():
                return SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=int(self.name[-1]))
            return SimpleNamespace(st_dev=2 if str(self) == "/" else 1,
                                   st_uid=0, st_mode=stat.S_IFDIR | 0o755)
        lstat = stat

    def output(args, **options):
        if args[0] == "/usr/sbin/blkid":
            assert args[-1] == "/dev/mmcblk0p4"
            return "\n".join(f"{k}={v}" for k, v in state.probe.items())
        assert args[0] == "/usr/bin/lsblk"
        parts = [dict(name=f"mmcblk0p{n}", type="part", fstype="ext4", label=label)
                 for n, label in enumerate(LABELS, 1)]
        return json.dumps(dict(blockdevices=[dict(name="mmcblk0", type="disk",
                                                 size=62579015680, pttype="dos", children=parts)]))

    namespace.update(Path=Fake, BACKUP_UUID=UUID, BOOT=Fake("/run/steve-factory/boot"),
                     CARD=Fake("/dev/mmcblk0"), expected_card_bytes=lambda:62579015680,
                     subprocess=SimpleNamespace(check_output=output),
                     os=SimpleNamespace(major=lambda n:179, minor=lambda n:n, geteuid=lambda:0,
                                        stat=lambda path:SimpleNamespace(st_dev=3)))
    return state


def reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError("Unexpectedly admitted a mismatched profile")


def exercise(namespace, operation="verify_backup_layout", cid=None):
    validate = namespace[operation]
    state = fixture(namespace, cid)
    result = validate()
    if operation == "identify_card":
        assert [p.device for p in result] == [1, 2, 3]
    if operation == "verified_boot_directory":
        assert str(result) == "/run/steve-factory/boot/boot"
    for key in list(state.files):
        if key == "/proc/cmdline" and operation != "identify_card":
            continue
        with patch.dict(state.files, {key: "1" if state.files[key] != "1" else "2"}):
            reject(validate)
    for key in state.probe:
        with patch.dict(state.probe, {key: "wrong"}):
            reject(validate)
    for key in state.links:
        if key.startswith("/dev/"):
            with patch.dict(state.links, {key: "/dev/mmcblk1p4"}):
                reject(validate)
    for offset in [440, 511] + [446 + n*16 + k for n in range(4) for k in (4, 8, 12)]:
        state.mbr[offset] ^= 1
        reject(validate)
        state.mbr[offset] ^= 1
    for parts in ([1,2,3], [1,2,3,4,5], [1,2,4]):
        state.parts = parts
        reject(validate)
    print("PASS", operation)


def main():
    namespace = {}
    exec(HOOK["CHECKS"].replace("@SIGNATURE@", "a1b2c3d4"), namespace)
    exercise(namespace)
    for name in ("factory-reset-recovery.py", "factory-reset-request.py"):
        sd = Path(__file__).with_name(name).read_text(encoding="utf-8")
        reject(HOOK["integrate"], sd, UUID, "a1b2c3d4")
    if len(sys.argv) == 2:
        for name, entry in (("request", "verified_boot_directory"), ("recovery", "identify_card")):
            source = Path(sys.argv[1], "factory-reset-"+name+".py").read_text(encoding="utf-8")
            for bad in ("x", "", "00000000-0000-0000-0000-000000000000", None):
                reject(HOOK["integrate"], source, bad, "a1b2c3d4")
            result = HOOK["integrate"](source, UUID, "a1b2c3d4")
            reject(HOOK["integrate"], result, UUID, "a1b2c3d4")
            reject(HOOK["integrate"], source+"\n", UUID, "a1b2c3d4")
            ns = {"__name__":"offline"}
            with patch.dict(sys.modules, {"fcntl":SimpleNamespace()}):
                exec(result, ns)
            # Feed the already-pinned CID only inside this synthetic test.
            cid = source.split('/device/cid").read_text().strip() != "')[1].split('"')[0]
            exercise(ns, entry, cid)


if __name__ == "__main__":
    main()
