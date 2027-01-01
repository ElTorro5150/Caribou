"""Apply a verified Orange Pi data snapshot before the display or upload writers start."""
import json
import os
from pathlib import Path
import pwd
import re
import runpy
import shutil
import stat
import sqlite3
import sys
import tarfile

HERE = Path(__file__).resolve().parent
# Python isolated mode excludes the script directory. Add only the installed helper directory.
sys.path.insert(0, str(HERE))
from restore_transaction import Transaction
from bundle import local_limit, tar_preflight

STATE = Path("/var/lib/steveos-ssmp")
PHOTOS = Path("/var/lib/steveos-frameos-smoke/assets")
WEATHER = Path("/var/lib/steveos-weather")
PRIVATE = Path("/var/lib/caribou-restore")
PREFERENCES = {"settings/slideshow.json", "settings/wifi_strength.json", "settings/matter_labels.json"}
SETTINGS = PREFERENCES | {"settings/display_schedule.json", "settings/weather_settings.json", "settings/startup_splash.json"}
MAX_ARCHIVE = 9 * 1024**3


def plan(archive, extracted, schedule):
    tar_preflight(archive, local_snapshot=True)
    # Check every checksum. Never extract or open the discarded authentication database.
    backup = runpy.run_path(str(HERE.parent / "steve-backup.py"))
    backup["verify"](archive, extracted, frame_data_only=True)
    changes = {}
    for file in extracted.rglob("*"):
        if not file.is_file():
            continue
        name = file.relative_to(extracted).as_posix()
        if name.startswith("database/"):
            raise ValueError("unexpected staged database")
        # Older snapshots also contain disposable render caches. Verify them
        # with the rest of the archive, but never write them to owner storage.
        if backup["orange_pi_generated"](name):
            continue
        if not name.startswith("photos/") and name not in SETTINGS:
            raise ValueError("Unexpected Orange Pi restore file")
        if file.stat().st_size > local_limit(name):
            raise ValueError("Oversized restore file")
        if name in PREFERENCES:
            value = json.loads(file.read_text(encoding="utf-8"), object_pairs_hook=backup["unique_fields"])
            changes[name] = backup["preference"](name, value)
        elif name in SETTINGS:
            value = json.loads(file.read_text(encoding="utf-8"))
            if not isinstance(value, dict):
                raise ValueError("Invalid saved settings")
            if name == "settings/display_schedule.json":
                value["timezone"] = json.loads(schedule.read_text(encoding="utf-8"))["timezone"]
            changes[name] = json.dumps(value).encode("utf-8")
        else:
            # Check in verified staging, before committing any settings or photos.
            # FrameOS #1041. A misleading .jpg extension must not admit QOI data.
            with file.open("rb") as source:
                if source.read(4) == b"qoif":
                    raise ValueError("Unsupported QOI photo in backup")
            changes[name] = file
    if not changes:
        raise ValueError("Empty restore")
    return changes


def copy_archive(name, destination, uid):
    if not isinstance(name, str) or not re.fullmatch(r"steve-[0-9]{8}T[0-9]{6}-[0-9]{6}Z[.]tar", name):
        raise ValueError("Invalid backup name")
    directory = Transaction.directory(STATE / "backups", {uid})
    try:
        # A missing backup mount must not expose stale snapshots on the OS disk.
        # Interrupted restore rollback uses its own journal and never needs the card.
        expected = os.environ.get("CARIBOU_EMMC_BACKUP_DEVICE_ID")
        device = os.fstat(directory).st_dev
        if expected is not None and (expected != f"{os.major(device)}:{os.minor(device)}"
                                     or device == STATE.stat().st_dev):
            raise ValueError("Dedicated backup volume is not mounted")
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as source:
            entry = os.fstat(source.fileno())
            if (not stat.S_ISREG(entry.st_mode) or entry.st_uid != uid or entry.st_nlink != 1
                    or stat.S_IMODE(entry.st_mode) != 0o600 or entry.st_size > MAX_ARCHIVE
                    or shutil.disk_usage(PRIVATE).free < entry.st_size * 4 + 128 * 1024**2):
                raise ValueError("Backup could not be admitted or there is insufficient space")
            with destination.open("xb") as output:
                remaining = entry.st_size
                while remaining:
                    chunk = source.read(min(1024**2, remaining))
                    if not chunk:
                        raise ValueError("Backup changed while reading")
                    output.write(chunk)
                    remaining -= len(chunk)
    finally:
        os.close(directory)


def retire(checkpoint, job):
    job.unlink(missing_ok=True)
    directory = os.open(PRIVATE, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
        retired = checkpoint.with_name("retired")
        checkpoint.rename(retired)
        os.fsync(directory)
    finally:
        os.close(directory)
    shutil.rmtree(retired)


def run():
    retired = PRIVATE / "retired"
    if retired.exists():
        shutil.rmtree(retired)
    checkpoint = PRIVATE / "checkpoint"
    job = PRIVATE / "request"
    if not checkpoint.exists() and not job.exists():
        return
    result = PRIVATE / "result"
    if checkpoint.exists() and (checkpoint / "journal.json").is_file():
        owner = pwd.getpwnam("admin")
        txn = Transaction({"photos": PHOTOS, "settings": STATE}, checkpoint,
                          owner_uid=owner.pw_uid, owner_gid=owner.pw_gid, weather_root=WEATHER, frame_root=PHOTOS.parent)
        try:
            phase = txn.load()["phase"]
            txn.recover()
            result.write_text("Backup restored." if phase == "complete"
                              else "Interrupted restore rolled back.", encoding="ascii")
        finally:
            txn.close()
        retire(checkpoint, job)
        return
    if checkpoint.exists():
        retire(checkpoint, job)
        result.write_text("Interrupted restore stopped before applying changes.", encoding="ascii")
        return
    checkpoint.mkdir(mode=0o700)
    txn = None
    try:
        owner = pwd.getpwnam("admin")
        archive = checkpoint / "backup.tar"
        copy_archive(json.loads(job.read_text(encoding="ascii")), archive, owner.pw_uid)
        # The backup verifier confines extraction to /tmp. PrivateTmp isolates this service's sandbox.
        import tempfile
        with tempfile.TemporaryDirectory(prefix="caribou-restore-", dir="/tmp") as work:
            changes = plan(archive, Path(work) / "data", STATE / "display_schedule.json")
            txn = Transaction({"photos": PHOTOS, "settings": STATE}, checkpoint,
                              owner_uid=owner.pw_uid, owner_gid=owner.pw_gid, weather_root=WEATHER, frame_root=PHOTOS.parent)
            txn.prepare(changes)
        txn.apply()
        result.write_text("Backup restored.", encoding="ascii")
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error, tarfile.TarError):
        if txn and (checkpoint / "journal.json").is_file():
            txn.recover()
        result.write_text("Restore failed. Check the backup and available space.", encoding="ascii")
    finally:
        if txn:
            txn.close()
    # Recovery errors leave the durable checkpoint and block dependent writers.
    retire(checkpoint, job)


if __name__ == "__main__":
    run()
