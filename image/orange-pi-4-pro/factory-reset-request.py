"""Commit a confirmed touchscreen reset request to the booted Orange Pi SD card."""
import argparse
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import tempfile
import time

ENABLED = Path("/usr/lib/steve-factory/enabled")
ENABLE_TOKEN = b"factory-reset-test-v1\n"
DRAFT = Path("/run/steveos-wifi-picker/settings.json")
BOOT = Path("/run/steve-factory/boot")
CARD = Path("/dev/mmcblk1")
MEDIA = Path(__file__).with_name("factory-reset-media.py")
LABELS = ("STEVE_BOOT", "STEVE_SYSTEM", "STEVE_RECOVERY")
NORMAL = b"factory_reset_stage=normal\n"
RECOVERY = b"factory_reset_stage=recovery\n"


def read_private(path, limit):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
                or info.st_mode & 0o022 or info.st_size > limit):
            raise ValueError(f"Unsafe factory reset file: {path.name}")
        return stream.read(limit + 1)


def confirmed(photos):
    draft = json.loads(read_private(DRAFT, 8192))
    if not isinstance(draft, dict):
        raise ValueError("Invalid touchscreen reset state")
    started = draft.get("resetStarted")
    if (draft.get("step") != "reset" or draft.get("keepPhotos") is not (photos == "keep")
            or type(started) not in (int, float) or not 0 <= started <= time.monotonic() - 10):
        raise ValueError("The reset countdown and photo confirmation are required")


def block_device(path):
    info = path.lstat()
    if not stat.S_ISBLK(info.st_mode):
        raise ValueError(f"Expected a block device for {path.name}")
    return info.st_rdev


def verified_boot_directory():
    card_sys = Path("/sys/class/block/mmcblk1")
    if (card_sys / "device/type").read_text().strip() != "SD":
        raise ValueError("Factory reset requires the Orange Pi SD slot")
    block_device(CARD)
    runpy.run_path(str(MEDIA))["verify_device"](CARD, card_sys)
    result = subprocess.check_output(
        ["/usr/bin/lsblk", "--json", "--bytes", "--output",
         "NAME,TYPE,PTTYPE,FSTYPE,LABEL", str(CARD)], encoding="utf-8", timeout=3)
    disks = json.loads(result)["blockdevices"]
    if len(disks) != 1:
        raise ValueError("Expected one Orange Pi SD card")
    disk = disks[0]
    if (disk["name"], disk["type"], disk["pttype"]) != (CARD.name, "disk", "dos"):
        raise ValueError("Expected an MBR SD card in the onboard slot")
    partitions = disk.get("children", [])
    found = [(p["name"], p["type"], p["fstype"], p["label"]) for p in partitions]
    expected = [(f"{CARD.name}p{number}", "part", "ext4", label) for number, label in enumerate(LABELS, 1)]
    if found != expected:
        raise ValueError("The SD partitions do not match this image")
    boot_dev = block_device(CARD.with_name(f"{CARD.name}p1"))
    system_dev = block_device(CARD.with_name(f"{CARD.name}p2"))
    if (Path("/").stat().st_dev != system_dev or BOOT.resolve(strict=True) != BOOT
            or BOOT.stat().st_dev != boot_dev or not BOOT.is_mount()):
        raise ValueError("The factory reset system and stable boot mounts do not match")
    boot_dir = BOOT / "boot"
    info = boot_dir.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
            or info.st_dev != boot_dev or boot_dir.is_mount()):
        raise ValueError("The stable boot directory is unsafe")
    return boot_dir


def publish(path, content, mode):
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)


def commit(boot, photos):
    if photos not in {"keep", "delete"}:
        raise ValueError("Invalid photo choice")
    marker = boot / "factory-reset.pending"
    request = boot / "factory-reset-request.json"
    expected = {"version": 1, "photos": photos}
    state = read_private(marker, 64)
    if state == RECOVERY:
        saved = json.loads(read_private(request, 256))
        if saved != expected or type(saved["version"]) is not int:
            raise ValueError("A different factory reset request is already pending")
        return
    if state != NORMAL:
        raise ValueError("Unrecognized factory boot stage")
    # Commit the request first. A power cut here leaves the normal system selected.
    publish(request, (json.dumps(expected) + "\n").encode("ascii"), 0o600)
    publish(marker, RECOVERY, 0o644)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photos", choices=("keep", "delete"))
    args = parser.parse_args()
    try:
        if read_private(ENABLED, len(ENABLE_TOKEN)) != ENABLE_TOKEN:
            raise ValueError("Factory recovery is unavailable on this image")
        confirmed(args.photos)
        commit(verified_boot_directory(), args.photos)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc
    print("Factory reset request prepared")


if __name__ == "__main__":
    main()
