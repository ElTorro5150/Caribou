"""Read-only SD geometry checks shared by the reset request and recovery roots."""
import json
import os
from pathlib import Path
import stat
import struct


SECTOR = 512
PROFILE = Path(__file__).with_name("sd-layout.json")


def check_profile(parts):
    """Return the first sector after recovery. Never derive the profile from the target."""
    if not isinstance(parts, (list, tuple)) or len(parts) != 3:
        raise ValueError("Expected a three-partition SD profile")
    end = 65536  # Orange Pi bootloader area, in 512-byte sectors.
    for pair in parts:
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                or any(type(x) is not int for x in pair)):
            raise ValueError("Invalid SD partition profile")
        start, length = pair
        if start != (end + 2047) // 2048 * 2048 or length <= 0 or start + length > 2**32:
            raise ValueError("Unexpected SD partition bounds")
        end = start + length
    return end


def read_profile(path=PROFILE):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
                or info.st_mode & 0o222 or info.st_size > 512):
            raise ValueError("Unsafe SD layout profile")
        parts = json.loads(stream.read(513))
    check_profile(parts)
    return tuple(map(tuple, parts))


def validate_layout(expected, mbr, logical_sector, device_sectors, actual):
    end = check_profile(expected)
    if logical_sector != SECTOR or type(device_sectors) is not int or device_sectors < end:
        raise ValueError("The SD card must hold the complete image on 512-byte sectors")
    if (len(mbr) != SECTOR or mbr[510:] != b"\x55\xaa" or mbr[440:444] == bytes(4)
            or mbr[494:510] != bytes(16) or actual != expected):
        raise ValueError("SD partition table or kernel layout differs from the image")
    for index, bounds in enumerate(expected):
        entry = 446 + 16 * index
        if (mbr[entry] not in (0, 128) or mbr[entry + 4] != 0x83
                or struct.unpack_from("<II", mbr, entry + 8) != bounds):
            raise ValueError("SD partition differs from the installed image")
    return end * SECTOR


def verify_device(device, sysfs, *, signature=None):
    """Check the kernel and MBR independently, including during interrupted recovery."""
    expected = read_profile()
    fd = os.open(device, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISBLK(info.st_mode)
                or (sysfs / "dev").read_text().strip() != f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}"):
            raise ValueError("SD device identity changed")
        mbr = os.pread(fd, SECTOR, 0)
    finally:
        os.close(fd)
    if signature is not None and f"{int.from_bytes(mbr[440:444], 'little'):08x}" != signature:
        raise ValueError("SD disk signature does not match the booted recovery root")
    children = sorted(p for p in sysfs.iterdir() if (p / "partition").is_file())
    actual = []
    for number, part in enumerate(children, 1):
        if part.name != f"{device.name}p{number}" or int((part / "partition").read_text()) != number:
            raise ValueError("Unexpected SD partition number")
        actual.append((int((part / "start").read_text()), int((part / "size").read_text())))
    return validate_layout(expected, mbr, int((sysfs / "queue/logical_block_size").read_text()),
                           int((sysfs / "size").read_text()), tuple(actual))
