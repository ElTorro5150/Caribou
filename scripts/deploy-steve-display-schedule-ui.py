#!/usr/bin/env python3
"""Deploy the authenticated iPhone display-schedule UI to Steve's live uploader.

The deploy is atomic per file, reloads Gunicorn with SIGHUP (no sudo), verifies
the new worker and routes, and restores the previous files if verification fails.
"""

from __future__ import annotations

import hashlib
import os
import pwd
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROOT = Path("/srv/frameos/steve5150")
LIVE = ROOT / "app/steve5150"
BACKUP = ROOT / "reviewed/display-schedule-ui-predeploy"

FILES = {
    REPO / "steve5150/app.py": LIVE / "app.py",
    REPO / "steve5150/display_schedule.py": LIVE / "display_schedule.py",
    REPO / "steve5150/templates/index.html": LIVE / "templates/index.html",
    REPO / "steve5150/static/steve5150.js": LIVE / "static/steve5150.js",
    REPO / "steve5150/static/steve5150.css": LIVE / "static/steve5150.css",
}


def output(*args: str) -> str:
    return subprocess.check_output(args, text=True).strip()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_copy(source: Path, target: Path) -> None:
    if target.is_symlink():
        raise RuntimeError(f"Refusing symlink target: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + f".schedule-{os.getpid()}.tmp")
    temp.unlink(missing_ok=True)
    shutil.copyfile(source, temp)
    os.chmod(temp, 0o600)
    os.replace(temp, target)


def master_pid() -> int:
    pid = int(output("systemctl", "show", "steve5150-app.service", "-p", "MainPID", "--value") or "0")
    if pid <= 0:
        raise RuntimeError("Uploader MainPID is invalid")
    return pid


def child_pids(master: int) -> set[int]:
    result = subprocess.run(
        ["pgrep", "-P", str(master)],
        capture_output=True,
        text=True,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError("pgrep failed")
    return {int(line) for line in result.stdout.splitlines() if line.strip().isdigit()}


def wait_for_reload(master: int, before_children: set[int], timeout: float = 30.0) -> set[int]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if output("systemctl", "is-active", "steve5150-app.service") != "active":
            time.sleep(0.25)
            continue
        if master_pid() != master:
            raise RuntimeError("Gunicorn master changed unexpectedly during HUP reload")
        children = child_pids(master)
        if children and children != before_children:
            time.sleep(1.0)
            return children
        time.sleep(0.25)
    raise RuntimeError("Gunicorn did not load a new worker within 30 seconds")


def verify_http() -> None:
    with urllib.request.urlopen("http://127.0.0.1:5151/healthz", timeout=5) as response:
        if response.status != 200:
            raise RuntimeError(f"healthz returned {response.status}")

    with urllib.request.urlopen("http://127.0.0.1:5151/", timeout=5) as response:
        page = response.read().decode("utf-8")
    for token in ('id="scheduleCard"', 'id="wakeTime" type="time"', 'id="sleepTime" type="time"'):
        if token not in page:
            raise RuntimeError(f"Live page missing {token}")

    try:
        urllib.request.urlopen("http://127.0.0.1:5151/api/display-schedule", timeout=5)
    except urllib.error.HTTPError as exc:
        if exc.code != 401:
            raise RuntimeError(f"display-schedule unauthenticated status was {exc.code}") from exc
    else:
        raise RuntimeError("display-schedule endpoint unexpectedly allowed unauthenticated access")


def restore(master: int, backup_files: dict[Path, Path]) -> None:
    for live, saved in backup_files.items():
        if saved.exists():
            atomic_copy(saved, live)
        elif live.exists():
            live.unlink()
    old_children = child_pids(master)
    os.kill(master, signal.SIGHUP)
    wait_for_reload(master, old_children)
    verify_http()


def main() -> None:
    if pwd.getpwuid(os.getuid()).pw_name != "sonic":
        raise RuntimeError("This deploy must run as sonic")
    if output("systemctl", "is-active", "steve5150-app.service") != "active":
        raise RuntimeError("Uploader service must be active")

    master = master_pid()
    if Path(f"/proc/{master}").stat().st_uid != os.getuid():
        raise RuntimeError("Uploader master is not owned by sonic")

    # Compile/import-check reviewed server code before changing production.
    subprocess.run(
        [
            str(ROOT / "venv/bin/python"),
            "-m",
            "py_compile",
            str(REPO / "steve5150/app.py"),
            str(REPO / "steve5150/display_schedule.py"),
        ],
        check=True,
    )

    BACKUP.mkdir(parents=True, exist_ok=True)
    backup_files: dict[Path, Path] = {}
    for source, live in FILES.items():
        relative = live.relative_to(LIVE)
        saved = BACKUP / relative
        backup_files[live] = saved
        saved.parent.mkdir(parents=True, exist_ok=True)
        if not saved.exists() and live.exists():
            shutil.copyfile(live, saved)
            os.chmod(saved, 0o600)

    before = child_pids(master)
    if not before:
        raise RuntimeError("Uploader has no worker before deploy")

    try:
        for source, live in FILES.items():
            atomic_copy(source, live)

        for source, live in FILES.items():
            if sha(source) != sha(live):
                raise RuntimeError(f"Installed hash mismatch for {live}")

        os.kill(master, signal.SIGHUP)
        after = wait_for_reload(master, before)
        verify_http()

        print(f"master_pid={master}")
        print(f"worker_before={sorted(before)}")
        print(f"worker_after={sorted(after)}")
        for source, live in FILES.items():
            print(f"installed={live} sha256={sha(live)}")
        print("PASS: authenticated iPhone display-schedule UI is live.")
    except Exception:
        print("ROLLBACK: restoring previous uploader UI", flush=True)
        restore(master, backup_files)
        raise


if __name__ == "__main__":
    main()
