"""Finish an owner-requested factory reset from the dedicated Linux recovery root."""

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import stat
import struct
import subprocess
import tempfile


SERVICE_ROOT = Path("/usr/lib/steve-factory")
STATE = Path("/var/lib/steve-factory")
RUNTIME = Path("/run/steve-factory")
CARD_NAME = "mmcblk1"
MEDIA = Path(__file__).with_name("factory-reset-media.py")
PHOTO_STORE = Path("var/lib/steveos-frameos-smoke/assets")
MARKER = "factory-reset.pending"
REQUEST = "factory-reset-request.json"
NORMAL = b"factory_reset_stage=normal\n"
PENDING = b"factory_reset_stage=recovery\n"
BLKGETSIZE64 = 0x80081272
BLKFLSBUF = 0x1261


@dataclass(frozen=True)
class Partition:
    path: Path
    sysfs: Path
    device: int
    partuuid: str


def output(*args):
    return subprocess.check_output(args, text=True)


def fsync_dir(path):
    descriptor = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def publish(path, data, *, mode=0o600):
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        fsync_dir(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_small(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != 0 or info.st_mode & 0o022):
            raise ValueError(f"Unsafe reset control file: {path.name}")
        data = stream.read(4097)
    if len(data) > 4096:
        raise ValueError(f"Oversized reset control file: {path.name}")
    return data


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key in reset data")
        result[key] = value
    return result


def read_object(path):
    value = json.loads(read_small(path), object_pairs_hook=unique_keys)
    if not isinstance(value, dict):
        raise ValueError(f"Expected a reset control object: {path.name}")
    return value


def private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError(f"Unsafe recovery directory: {path}")


def command_root(command_line):
    args = command_line.split()
    flags = [arg for arg in args if arg.split("=", 1)[0] == "steveos.factory_reset"]
    roots = [arg for arg in args if arg.startswith("root=")]
    if flags != ["steveos.factory_reset=1"] or len(roots) != 1:
        raise ValueError("Factory recovery requires an explicit kernel boot mode and root")
    match = re.fullmatch(r"root=PARTUUID=([0-9a-fA-F]{8})-03", roots[0])
    if not match or match[1] == "00000000":
        raise ValueError("Factory recovery must be booted from MBR partition 3")
    return match[1].lower()


def dev_string(number):
    return f"{os.major(number)}:{os.minor(number)}"


def block_number(path):
    info = path.lstat()
    if not stat.S_ISBLK(info.st_mode):
        raise ValueError(f"Expected a block device: {path}")
    return info.st_rdev


def identify_card():
    if os.geteuid() != 0:
        raise ValueError("Factory recovery requires root")
    compatibles = Path("/sys/firmware/devicetree/base/compatible").read_bytes().split(b"\0")
    if b"xunlong,orangepi-4-pro" not in compatibles:
        raise ValueError("Factory recovery is limited to the Orange Pi 4 Pro")
    signature = command_root(Path("/proc/cmdline").read_text())
    booted_device = os.stat("/").st_dev
    root_sys = (Path("/sys/dev/block") / dev_string(booted_device)).resolve(strict=True)
    card_sys = root_sys.parent
    if card_sys.name != CARD_NAME:
        raise ValueError("Recovery root is not on onboard MMC storage")
    if (card_sys / "device/type").read_text().strip() != "SD":
        raise ValueError("Recovery root is not on an SD card")
    # The active filesystem can be incomplete on a resumed reset. Check its
    # boundaries here and validate its contents only when the journal allows.
    runpy.run_path(str(MEDIA))["verify_device"](Path("/dev") / CARD_NAME, card_sys, signature=signature)
    partitions = []
    for number in (1, 2, 3):
        path = Path(f"/dev/{card_sys.name}p{number}")
        device = block_number(path)
        sysfs = (Path("/sys/dev/block") / dev_string(device)).resolve(strict=True)
        partuuid = f"{signature}-{number:02}"
        by_uuid = (Path("/dev/disk/by-partuuid") / partuuid).resolve(strict=True)
        if (sysfs.parent != card_sys or sysfs.name != path.name or path != by_uuid
                or (sysfs / "partition").read_text().strip() != str(number)):
            raise ValueError("Factory SD partition identity changed")
        partitions.append(Partition(path, sysfs, device, partuuid))
    if partitions[2].device != booted_device:
        raise ValueError("Live recovery root does not match the requested partition")
    return partitions


def check_filesystem(partition, label):
    if block_number(partition.path) != partition.device:
        raise ValueError("Factory SD device changed")
    probe = output("/usr/sbin/blkid", "-p", "-o", "export", str(partition.path))
    fields = dict(line.split("=", 1) for line in probe.splitlines() if "=" in line)
    if (fields.get("LABEL") != label or fields.get("TYPE") != "ext4"
            or fields.get("PART_ENTRY_SCHEME") != "dos"
            or fields.get("PART_ENTRY_UUID", "").lower() != partition.partuuid):
        raise ValueError(f"Expected an ext4 {label} partition on the admitted factory SD")


def mount_records():
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            lines = (proc / "mountinfo").read_text().splitlines()
        except (FileNotFoundError, ProcessLookupError):
            continue
        for line in lines:
            yield line.split()


def require_offline(partition):
    if block_number(partition.path) != partition.device:
        raise ValueError("Factory SD device changed")
    if any(fields[2] == dev_string(partition.device) for fields in mount_records()):
        raise ValueError(f"Factory partition is mounted: {partition.path.name}")
    if any((partition.sysfs / "holders").iterdir()):
        raise ValueError(f"Factory partition is in use: {partition.path.name}")


@contextmanager
def mount_partition(partition, where, *, writable):
    require_offline(partition)
    private_directory(where)
    options = "rw,nosuid,nodev,noexec" if writable else "ro,noload,nosuid,nodev,noexec"
    subprocess.run(["/usr/bin/mount", "-t", "ext4", "-o", options, str(partition.path), str(where)],
                   check=True)
    try:
        if where.stat().st_dev != partition.device:
            raise ValueError("Mounted factory partition does not match the admitted device")
        yield where
    finally:
        subprocess.run(["/usr/bin/umount", str(where)], check=True)


def pinned_seed(service_root):
    metadata = read_object(service_root / "pristine-root.json")
    if set(metadata) != {"size", "sha256"}:
        raise ValueError("Invalid factory seed metadata")
    size, sha256 = metadata["size"], metadata["sha256"]
    if (type(size) is not int or size <= 0 or size % 512
            or not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256)):
        raise ValueError("Invalid factory seed size or SHA-256")
    return size, sha256


def byte_size(device):
    return struct.unpack("=Q", fcntl.ioctl(device.fileno(), BLKGETSIZE64, bytes(8)))[0]


def replace_main(partition, source_path, source_device, seed_size, seed_sha, root_io, *, display=False):
    reference = os.open(source_path, os.O_PATH | os.O_NOFOLLOW)
    try:
        info = os.fstat(reference)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != 0
                or info.st_mode & 0o022 or info.st_dev != source_device
                or info.st_size != seed_size):
            raise ValueError("Unsafe or incorrectly sized factory seed")
        descriptor = os.open(f"/proc/self/fd/{reference}", os.O_RDONLY)
        with os.fdopen(descriptor, "rb", buffering=0) as source:
            checking = progress_segment("Checking the factory image.", 5, 30, seed_size, display=display)
            if (root_io["_digest"](source, seed_size, checking) != seed_sha
                    or root_io["_source_state"](os.fstat(source.fileno())) != root_io["_source_state"](info)):
                raise ValueError("Factory seed failed SHA-256 verification")
            require_offline(partition)
            descriptor = os.open(partition.path, os.O_RDWR | os.O_EXCL | os.O_NOFOLLOW)
            with os.fdopen(descriptor, "r+b", buffering=0) as target:
                opened = os.fstat(target.fileno())
                if not stat.S_ISBLK(opened.st_mode) or opened.st_rdev != partition.device:
                    raise ValueError("Factory partition changed when opened")
                if byte_size(target) != seed_size:
                    raise ValueError("Factory partition size does not match the pinned seed")
                writing = progress_segment("Restoring the factory system.", 30, 60, seed_size, display=display)
                source.seek(0)
                written = 0
                for block in root_io["_blocks"](source, seed_size):
                    pending = memoryview(block)
                    while pending:
                        count = target.write(pending)
                        if not count:
                            raise OSError("Factory partition write made no progress")
                        pending = pending[count:]
                    written += len(block)
                    writing(written)
                os.fsync(target.fileno())
                fcntl.ioctl(target.fileno(), BLKFLSBUF)
                verifying = progress_segment("Reading back and verifying the system.", 60, 90, seed_size, display=display)
                if (byte_size(target) != seed_size or root_io["_digest"](target, seed_size, verifying) != seed_sha
                        or root_io["_source_state"](os.fstat(source.fileno())) != root_io["_source_state"](info)):
                    raise OSError("Factory partition readback failed")
    finally:
        os.close(reference)


def request_mode(path):
    request = read_object(path)
    if (set(request) != {"version", "photos"} or type(request["version"]) is not int
            or request["version"] != 1 or request["photos"] not in ("keep", "delete")):
        raise ValueError("Invalid factory reset request")
    return request["photos"]


def run_transaction(boot, state, prepare, verify_backup, restore):
    marker = boot / MARKER
    request = boot / REQUEST
    if read_small(marker) != PENDING:
        raise ValueError("The candidate SD has no pending factory reset")
    photos = request_mode(request)
    journal = state / "phase.json"
    archive = state / "photo-archive"
    try:
        previous = read_object(journal)
    except FileNotFoundError:
        prepare(photos, archive)
        previous = {"photos": photos, "phase": "ready"}
        publish(journal, json.dumps(previous).encode())
    if (set(previous) != {"photos", "phase"} or previous["photos"] != photos
            or previous["phase"] not in ("ready", "complete")):
        raise ValueError("Factory reset journal does not match the boot request")
    if previous["phase"] == "ready":
        if photos == "keep":
            verify_backup(archive)
        restore(photos, archive)
        publish(journal, json.dumps({"photos": photos, "phase": "complete"}).encode())
    if archive.exists():
        shutil.rmtree(archive)
        fsync_dir(state)
    journal.unlink()
    fsync_dir(state)
    # Until this change is durable, another recovery boot can safely retry.
    publish(marker, NORMAL, mode=0o644)
    try:
        request.unlink()
        fsync_dir(boot)
    except OSError as error:
        print(f"Factory reset finished; inactive request cleanup failed: {error}", flush=True)


def check_partition_layout(partitions):
    """Keep the transaction on one three-partition device, including offline fixtures."""
    first = partitions[0]
    if not re.fullmatch(r"[0-9a-f]{8}-01", first.partuuid):
        raise ValueError("Expected the factory MBR identity")
    signature = first.partuuid[:-2]
    card_sys = first.sysfs.parent
    for number, partition in enumerate(partitions, 1):
        resolved = (Path("/sys/dev/block") / dev_string(partition.device)).resolve(strict=True)
        if (resolved != partition.sysfs or resolved.parent != card_sys
                or block_number(partition.path) != partition.device
                or (resolved / "partition").read_text().strip() != str(number)
                or partition.partuuid != f"{signature}{number:02}"):
            raise ValueError("Factory partitions must be on the same MBR device")


def report(message, *, display=False, percent=None, log=True):
    if log:
        print(message, flush=True)
    if display:
        bar = ""
        if percent is not None:
            filled = percent * 32 // 100
            bar = f"\n\n[{'=' * filled}{'-' * (32 - filled)}] {percent:3d}%"
        try:
            version = Path("/etc/steveos/build-version")
            brand = "Caribou" if version.is_file() and version.read_text().startswith("Caribou ") else "SteveOS"
            fd = os.open("/dev/tty1", os.O_WRONLY | os.O_NONBLOCK | os.O_NOCTTY)
            try:
                os.write(fd, (
                    f"\x1b[2J\x1b[H\x1b[?25l{brand} system reset\n\n"
                    f"{message}{bar}\n\nLeave the frame powered on.\n"
                ).encode())
            finally:
                os.close(fd)
        except OSError:
            pass


def progress_segment(message, start, end, total, *, display):
    report(message, display=display, percent=start)
    last = start

    def update(done):
        nonlocal last
        percent = min(end - 1, start + (end - start) * done // total)
        if display and percent > last:
            report(message, display=True, percent=percent, log=False)
            last = percent

    return update


def run_recovery(boot, active, recovery, *, state=STATE, runtime=RUNTIME, service_root=SERVICE_ROOT,
                 display=False):
    """Run recovery after the caller proves the identity of the three partitions."""
    check_partition_layout((boot, active, recovery))
    check_filesystem(boot, "STEVE_BOOT")
    check_filesystem(recovery, "STEVE_RECOVERY")
    private_directory(state)
    private_directory(runtime)
    library = service_root.lstat()
    if (state.stat().st_dev != recovery.device or library.st_dev != recovery.device
            or not stat.S_ISDIR(library.st_mode) or library.st_uid != 0 or library.st_mode & 0o022):
        raise ValueError("Factory seed and journal must live on the active recovery partition")
    size, sha256 = pinned_seed(service_root)
    photo_tools = runpy.run_path(str(service_root / "factory-reset-photos.py"))
    root_io = runpy.run_path(str(service_root / "factory-reset-root.py"))

    def prepare(photos, archive):
        check_filesystem(active, "STEVE_SYSTEM")
        if photos == "keep":
            report("Saving and checking your photos.", display=display, percent=0)
            private_directory(archive)
            fsync_dir(state)
            with mount_partition(active, runtime / "active", writable=False) as old:
                count = photo_tools["stage_photos"](old / PHOTO_STORE, archive)
            print(f"Factory reset staged {count} photos", flush=True)

    def restore(photos, archive):
        replace_main(active, service_root / "pristine-root.img", recovery.device, size, sha256, root_io, display=display)
        check_filesystem(active, "STEVE_SYSTEM")
        if photos == "keep":
            report("Putting your photos back.", display=display, percent=90)
            with mount_partition(active, runtime / "active", writable=True) as fresh:
                destination = fresh / PHOTO_STORE
                owner = destination.lstat()
                if (destination.resolve(strict=True) != destination or owner.st_dev != active.device
                        or not stat.S_ISDIR(owner.st_mode)):
                    raise ValueError("Factory photos path is not on the restored partition")
                # This branch restores the old photo catalog exactly, including whether
                # its owner kept the two samples bundled in the clean system.
                for sample in ("01.png", "02.png"):
                    (destination / sample).unlink(missing_ok=True)
                fsync_dir(destination)
                photo_tools["restore_photos"](archive, destination, uid=owner.st_uid, gid=owner.st_gid)
                photo_tools["verify_restored_photos"](archive, destination)

    lock = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with mount_partition(boot, runtime / "boot", writable=True) as control:
            boot_dir = control / "boot"
            info = boot_dir.lstat()
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                    or info.st_dev != boot.device or boot_dir.is_mount()):
                raise ValueError("The stable boot directory is unsafe")
            run_transaction(boot_dir, state, prepare, photo_tools["verify_staged_photos"], restore)
    finally:
        os.close(lock)
    report("System reset complete. Restarting for owner setup.", display=display, percent=100)


if __name__ == "__main__":
    try:
        report("Checking the recovery card.", display=True, percent=0)
        run_recovery(*identify_card(), display=True)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        report(f"Factory reset stopped: {error}", display=True)
        raise SystemExit(f"Factory reset stopped in recovery: {error}") from error
