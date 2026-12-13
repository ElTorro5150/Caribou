"""Start and observe the already-configured local snapshot service."""

from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import time


SERVICE = "steve-backup.service"
RESTORE = Path("/var/lib/caribou-restore")
ARCHIVES = Path("/var/lib/steveos-ssmp/backups")
ARCHIVE_PATTERN = r"steve-[0-9]{8}T[0-9]{6}-[0-9]{6}Z[.]tar"


def latest():
    return max((p.name for p in ARCHIVES.glob("steve-*.tar")
                if re.fullmatch(ARCHIVE_PATTERN, p.name) and not p.is_symlink() and p.is_file()), default=None)


def restore_status():
    try:
        return (RESTORE / "result").read_text(encoding="ascii")
    except FileNotFoundError:
        return ""


def queue_restore(name):
    # The private systemd state directory is writable only by this local root broker.
    with (RESTORE / "request.tmp").open("w", encoding="ascii") as request:
        json.dump(name, request)
        request.flush()
        os.fsync(request.fileno())
    (RESTORE / "request.tmp").replace(RESTORE / "request")
    fd = os.open(RESTORE, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    subprocess.run([SYSTEMCTL, "--no-block", "reboot"], capture_output=True, check=True, timeout=2)

SYSTEMCTL = "/usr/bin/systemctl"
BUSY = {"activating", "active", "reloading", "deactivating"}
PROPERTIES = ("LoadState", "ActiveState", "Result", "ExecMainExitTimestampMonotonic")
COMMAND_ERRORS = (OSError, subprocess.SubprocessError)


def unit_status():
    try:
        result = subprocess.run(
            [SYSTEMCTL, "show", *(f"--property={name}" for name in PROPERTIES), SERVICE],
            capture_output=True, text=True, check=True, timeout=2,
        )
    except COMMAND_ERRORS:
        return {}
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def archive_summary(api):
    try:
        backups = api("/api/status", timeout=3).get("backups")
        saved_at = backups.get("lastBackupAt") if isinstance(backups, dict) and backups.get("available") else None
        if type(saved_at) in (int, float) and saved_at > 0:
            return datetime.fromtimestamp(saved_at).astimezone().strftime("%Y-%m-%d %H:%M %Z")
    except (OSError, ValueError, OverflowError):
        pass
    return "Unavailable"


def initial(section, api):
    if section == "owner-restore":
        return {"step": section, "archive": latest(), "message": restore_status()}
    if section != "owner-backup":
        raise ValueError("Unknown backup menu")
    return {"step": section, "status": unit_status(), "lastBackup": archive_summary(api)}


def poll(state, api):
    request = state.get("request")
    if request is None:
        return False
    status = unit_status()
    state["status"] = status
    if status.get("ActiveState") in BUSY:
        return True
    stamp = status.get("ExecMainExitTimestampMonotonic")
    if status.get("LoadState") == "loaded" and stamp and stamp != "0" and stamp != request["previousExit"]:
        state.pop("request")
        state["lastBackup"] = archive_summary(api)
        state["message"] = ("Backup verified." if status.get("Result") == "success"
                            else "Backup failed. Check storage space and try again.")
    elif time.monotonic() - request["startedAt"] > 5:
        state.pop("request")
        state["message"] = "Backup could not be confirmed. Refresh before trying again."
    return True


def view(state):
    if state["step"] == "owner-restore":
        confirming = state.get("confirm", False)
        queued = (RESTORE / "request").is_file()
        return {
            "title": "Restore Backup",
            "description": ("Caribou will restart to restore photos and saved display settings."
                            if confirming else "Restore photos and saved display settings from the latest local backup."),
            "message": "Restarting to restore the backup." if queued else state["message"],
            "buttons": [
                [32, 395, 382, 78, "Restart and Restore" if confirming else "Review Restore",
                 "apply" if confirming else "review", False, not state["archive"] or queued],
                [32, 680, 310, 64, "Back to Settings", "back-settings", False, False],
            ],
            "lines": [[32, 278, "Local backup: " + (state["archive"] or "No backup found"), 1216],
                      [32, 326, "New photos, passkeys, Wi-Fi, and the current system time zone are kept.", 1216]],
        }
    status = state["status"]
    available = status.get("LoadState") == "loaded"
    pending = "request" in state
    working = status.get("ActiveState") in BUSY
    enabled = available and not pending and not working
    return {
        "title": "Back Up Now",
        "description": "Create a verified snapshot of your photos and settings on this frame.",
        "message": ("Backup is running." if working else "Backup requested." if pending
                    else state.get("message", "")),
        "buttons": [
            [32, 395, 382, 78, "Back Up Now", "start-backup", False, not enabled],
            [32, 680, 310, 64, "Back to Settings", "back-settings", False, False],
            [944, 680, 304, 64, "Refresh", "refresh", False, False],
        ],
        "lines": [[32, 318, "Last verified backup: " + state["lastBackup"], 1216]],
        "countdownRefresh": 2 if pending else None,
    }


def tap(state, choice, api):
    if state["step"] == "owner-restore":
        if choice == "review" and state["archive"]:
            state["confirm"] = True
        if choice == "apply" and state.get("confirm") and state["archive"] and not (RESTORE / "request").exists():
            try:
                queue_restore(state["archive"])
            except COMMAND_ERRORS:
                (RESTORE / "request").unlink(missing_ok=True)
                state["message"] = "Restore could not start. Try again."
        return
    if choice == "refresh":
        state.update(status=unit_status(), lastBackup=archive_summary(api))
        return
    if choice != "start-backup" or "request" in state:
        return
    status = unit_status()
    state["status"] = status
    if status.get("LoadState") != "loaded" or status.get("ActiveState") in BUSY:
        return
    try:
        subprocess.run(
            [SYSTEMCTL, "--no-block", "start", SERVICE], capture_output=True, check=True, timeout=2,
        )
    except COMMAND_ERRORS:
        state["message"] = "Backup could not start."
        return
    state.pop("message", None)
    state["request"] = {
        "previousExit": status.get("ExecMainExitTimestampMonotonic"),
        "startedAt": time.monotonic(),
    }
