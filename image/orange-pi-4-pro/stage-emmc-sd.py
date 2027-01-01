"""Pinned 50 MHz SD boot profile for the Orange Pi 4 Pro eMMC controller only.

Do not change SPI, eMMC, NVMe, or clock the SD and Wi-Fi controllers down.
The SD boot and pristine reset copies select a second DTB. Keep the vendor DTB intact.
"""
from pathlib import Path
import hashlib
import os
import struct
import sys

ORIGINAL = "sun60i-a733-orangepi-4-pro.dtb"
SLOW = "sun60i-a733-orangepi-4-pro-emmc50.dtb"
BASE = "boot/dtb-6.6.98-sun60iw2/allwinner/"
STOCK = "7e28765da5e7f7d13b0a1ffe8d89644eea52b277f5c91ae57834e4672cfa6961"
CONSERVATIVE = "92b781130f1f94fc0ce09fa57b4b9bb859f1156766dd1078049c0ee3c80d10b2"
SOURCE_ENV = "7e9ad3eadc6f8c4dc1e50a1eb6600274842153d2842f945b1e2851e4086d3625"
SD_ENV = "b2590f53c84833a7b7dc5d531a43198fdd043ef7b72a9bdc09c62597cd27d91c"
ENV = "boot/orangepiEnv.txt"
PROPERTIES = {141524: b"mmc-ddr-1_8v", 141536: b"mmc-hs200-1_8v", 141548: b"mmc-hs400-1_8v"}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def profile(data):
    # Offsets are valid only for this exact vendor DTB. Leave layout, symbols,
    # phandles, other buses, pins, voltage supplies and command queue untouched.
    require(hashlib.sha256(data).hexdigest() == STOCK, "Unknown vendor DTB")
    new = bytearray(data)
    strings = struct.unpack_from(">I", data, 12)[0]

    def prop(offset, expected, size):
        token, n, index = struct.unpack_from(">III", data, offset)
        require(token == 3 and n == size and
                data[strings + index:].split(b"\0", 1)[0] == expected, "DTB property mismatch")

    prop(141232, b"max-frequency", 4)
    require(struct.unpack_from(">I", data, 141244)[0] == 200000000, "Unexpected clock")
    struct.pack_into(">I", new, 141244, 50000000)
    for off, name in PROPERTIES.items():
        prop(off, name, 0)
        # A boolean is true if present, even with a zero cell. FDT_NOP replaces
        # the complete 12-byte record without shifting any subsequent bytes.
        struct.pack_into(">III", new, off, 4, 4, 4)
    require(hashlib.sha256(new).hexdigest() == CONSERVATIVE, "Unexpected DTB result")
    return bytes(new)


def sd_environment(data):
    """Change only fdtfile in the pinned factory environment before copying /boot."""
    require(hashlib.sha256(data).hexdigest() == SOURCE_ENV, "Unknown boot environment")
    line = b"fdtfile=allwinner/" + ORIGINAL.encode("ascii")
    require(data.splitlines().count(line) == 1, "Expected one vendor fdtfile")
    result = data.replace(line, b"fdtfile=allwinner/" + SLOW.encode("ascii"), 1)
    require(hashlib.sha256(result).hexdigest() == SD_ENV, "Unexpected 50 MHz environment")
    return result


def install(root):
    require(root.name == "stage-system" and root.is_absolute() and root.is_mount()
            and root.resolve() == root and root.is_relative_to("/mnt/steve-factory-build"),
            "Offline stage required")
    target = root / BASE
    require(target.resolve(strict=True) == target and (target / ORIGINAL).resolve() == target / ORIGINAL,
            "Unexpected DTB directory")
    env = root / ENV
    require(env.resolve(strict=True) == env and env.is_file() and env.stat().st_nlink == 1,
            "Unexpected boot environment path")
    data = profile((target / ORIGINAL).read_bytes())
    selected = sd_environment(env.read_bytes())
    with (target / SLOW).open("xb") as f:
        os.fchmod(f.fileno(), 0o644)
        f.write(data)
    require((target / SLOW).read_bytes() == data, "DTB write failed")
    # This is a disposable, offline factory filesystem. No mounted board is edited.
    env.write_bytes(selected)
    require(env.read_bytes() == selected, "Boot profile selection failed")
    print("FACTORY_EMMC_OPTION=PASS")
    print("FACTORY_SD_EMMC_HZ=50000000")


def check_image(boot, system):
    for fs in (boot, system):
        require(fs.content(BASE + SLOW) == profile(fs.content(BASE + ORIGINAL)),
                "Bad 50 MHz eMMC DTB")
        require(hashlib.sha256(fs.content(ENV)).hexdigest() == SD_ENV,
                "Expected 50 MHz SD boot selection")
    print("OFFLINE_EMMC_OPTION=PASS")
    print("OFFLINE_SD_EMMC_HZ=50000000")


if __name__ == "__main__":
    install(Path(sys.argv[1]))
