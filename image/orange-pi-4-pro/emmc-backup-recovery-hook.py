"""Admit only the owner's enrolled 40 GiB backup partition on Caribou 1.7.2.

This is an opt-in build transformation, like nvme-recovery-hook.py. Generic SD
images and the unexpanded eMMC keep their three-partition checks. Never infer
enrollment from a discovered partition. Pass the same filesystem UUID used by
the backup manager. The pinned inputs include the board's eMMC CID checks.
"""
from hashlib import sha256
import re


REQUEST = "acccba8c9aed80b7923b62801bb8a5f0bed9d0e9c597209fc40d56718edeeff3"
RECOVERY = "1ed5a6c7d3efff5e22932752f6b57dfad3177a4c763098c53ce9aad2b0cb0558"

# Both controllers are self-contained, including when the system root is offline.
CHECKS = r'''
BACKUP_LABEL = "CARIBOU_BACKUP"
EMMC_LAYOUT = ((65536, 393216), (458752, 10477568), (10936320, 20971520),
               (31907840, 83886080))


def verify_backup_layout():
    """Check kernel and on-disk geometry without writing or mounting anything."""
    disk = Path("/dev/mmcblk0")
    parent = Path("/sys/class/block/mmcblk0").resolve(strict=True)
    if (disk.is_symlink() or not disk.is_block_device()
            or (parent / "device/type").read_text().strip() != "MMC"
            or int((parent / "queue/logical_block_size").read_text()) != 512
            or int((parent / "size").read_text()) != 122224640):
        raise ValueError("Unexpected eMMC for backup recovery")
    with disk.open("rb", buffering=0) as device:
        mbr = device.read(512)
    if (len(mbr) != 512 or mbr[510:] != b"\x55\xaa"
            or mbr[440:444][::-1].hex() != "@SIGNATURE@"):
        raise ValueError("Unexpected eMMC partition table")
    actual = {p.name for p in parent.iterdir() if (p / "partition").is_file()}
    if actual != {f"mmcblk0p{n}" for n in (1, 2, 3, 4)}:
        raise ValueError("Missing or unexpected eMMC partition")
    for number, (start, size) in enumerate(EMMC_LAYOUT, 1):
        name = f"mmcblk0p{number}"
        node = disk.with_name(name)
        sysfs = parent / name
        partuuid = f"@SIGNATURE@-{number:02}"
        entry = 446 + (number - 1) * 16
        if (mbr[entry + 4] != 0x83
                or int.from_bytes(mbr[entry+8:entry+12], "little") != start
                or int.from_bytes(mbr[entry+12:entry+16], "little") != size
                or sysfs.resolve(strict=True) != sysfs
                or int((sysfs / "partition").read_text()) != number
                or int((sysfs / "start").read_text()) != start
                or int((sysfs / "size").read_text()) != size
                or node.is_symlink() or not node.is_block_device()
                or (Path("/dev/disk/by-partuuid") / partuuid).resolve(strict=True) != node):
            raise ValueError(f"Unexpected eMMC identity or geometry on {name}")
        device = node.stat().st_rdev
        if (sysfs / "dev").read_text().strip() != f"{os.major(device)}:{os.minor(device)}":
            raise ValueError(f"Wrong eMMC device number for {name}")
    # p2 can be mid-replacement during a retry. Only p4 needs an extra FS probe.
    probe = subprocess.check_output(
        ["/usr/sbin/blkid", "-p", "-o", "export", "/dev/mmcblk0p4"],
        text=True, timeout=4)
    fields = dict(line.split("=", 1) for line in probe.splitlines() if "=" in line)
    expected = {"PART_ENTRY_SCHEME": "dos", "PART_ENTRY_UUID": "@SIGNATURE@-04",
                "TYPE": "ext4", "LABEL": BACKUP_LABEL, "UUID": BACKUP_UUID}
    if any(fields.get(k) != v for k, v in expected.items()):
        raise ValueError("The enrolled eMMC backup filesystem did not match")


'''


def integrate(source, uuid, signature):
    """Return the updated request or recovery script. Never modify the input."""
    if (not isinstance(uuid, str)
            or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", uuid)
            or uuid.replace("-", "") == "0" * 32):
        raise ValueError("Expected the enrolled ext4 UUID")
    if not isinstance(signature, str) or not re.fullmatch(r"[0-9a-f]{8}", signature) or signature == "00000000":
        raise ValueError("Expected the enrolled DOS disk signature")
    digest = sha256(source.encode("utf-8")).hexdigest()
    if digest == REQUEST:
        entry = "def verified_boot_directory():"
        anchor = "    if found != expected:"
        replacement = ('    expected.append(("mmcblk0p4", "part", "ext4", BACKUP_LABEL))\n'
                       "    verify_backup_layout()\n" + anchor)
    elif digest == RECOVERY:
        entry = "def identify_card():"
        anchor = "    if present != expected:"
        # The reset transaction still receives exactly p1, p2 and p3.
        replacement = ('    expected.add("mmcblk0p4")\n'
                       "    verify_backup_layout()\n" + anchor)
    else:
        raise ValueError("Unknown eMMC reset controller")
    if source.count(entry) != 1 or source.count(anchor) != 1:
        raise ValueError("Unexpected eMMC controller structure")
    result = source.replace(anchor, replacement).replace(
        entry, f'BACKUP_UUID = "{uuid}"\n' + CHECKS.replace("@SIGNATURE@", signature) + entry)
    compile(result, "owner eMMC reset controller", "exec")
    return result
