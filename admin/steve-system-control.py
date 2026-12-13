"""Root-owned, isolated helper for fixed Steve management actions."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

STATE_DIR = Path("/var/lib/steve-system-control")
COMMANDS = {
    "restart-frameos": ["/usr/bin/systemctl", "restart", "frameos.service"],
    "restart-uploader": ["/usr/bin/systemd-run", "--quiet", "--collect", "--unit=steve-uploader-restart", "--on-active=2s", "--timer-property=AccuracySec=100ms", "/usr/bin/systemctl", "try-restart", "steve5150-app.service", "steve5150-remote.service"],
    "reboot": ["/usr/bin/systemctl", "--no-block", "reboot"],
    "shutdown": ["/usr/bin/systemctl", "--no-block", "poweroff"],
}
COOLDOWN = 60


def trusted_state_directory():
    directory = STATE_DIR.stat()
    return not STATE_DIR.is_symlink() and directory.st_uid == 0 and not directory.st_mode & 0o077


def perform(action: str, *, dry_run=False) -> dict:
    if action not in COMMANDS:
        raise ValueError("invalid_action")
    if dry_run:
        return {"ok": True, "dryRun": True, "command": COMMANDS[action]}
    if os.geteuid() != 0:
        raise PermissionError("root_required")
    if not trusted_state_directory():
        raise PermissionError("unsafe_state_directory")
    import fcntl
    fd = os.open(STATE_DIR / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state_path = STATE_DIR / "last-action.json"
        now = int(time.time())
        if state_path.exists():
            if state_path.is_symlink():
                raise PermissionError("unsafe_state_file")
            with state_path.open("rb") as handle:
                previous = json.loads(handle.read(1025))
            previous_time = previous.get("timestamp")
            if type(previous_time) is not int:
                raise ValueError("invalid_state")
            # Future timestamps also fail closed following a clock adjustment.
            if now - previous_time < COOLDOWN:
                return {"ok": False, "error": "cooldown", "retryAfter": max(1, COOLDOWN - (now-previous_time))}
        # Reserve the action before invoking systemctl. Duplicate requests cannot
        # repeat it, including while a restart or shutdown is still in progress.
        temp_fd, temp_name = tempfile.mkstemp(dir=STATE_DIR, prefix="last-action.")
        try:
            with os.fdopen(temp_fd, "w") as handle:
                json.dump({"timestamp": now, "action": action}, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, state_path)
            directory_fd = os.open(STATE_DIR, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            Path(temp_name).unlink(missing_ok=True)
        subprocess.run(COMMANDS[action], check=True, timeout=20, capture_output=True)
        return {"ok": True, "action": action, "result": "completed" if action == "restart-frameos" else "requested"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=COMMANDS)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        result = perform(args.action, dry_run=args.dry_run)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
        result = {"ok": False, "error": "system_action_failed"}
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
