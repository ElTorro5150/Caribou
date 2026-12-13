#!/usr/bin/env python3
"""Deploy SSMP photo management with rollback and photo-library preservation."""

from __future__ import annotations

import hashlib
import importlib.util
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
BACKUP = ROOT / "reviewed/photo-manager-predeploy"

FILES = {
    REPO / "steve5150/app.py": LIVE / "app.py",
    REPO / "steve5150/display_schedule.py": LIVE / "display_schedule.py",
    REPO / "steve5150/frameos_control.py": LIVE / "frameos_control.py",
    REPO / "steve5150/weather.py": LIVE / "weather.py",
    REPO / "steve5150/templates/index.html": LIVE / "templates/index.html",
    REPO / "steve5150/static/steve5150.js": LIVE / "static/steve5150.js",
    REPO / "steve5150/static/steve5150.css": LIVE / "static/steve5150.css",
}


def output(*args: str) -> str:
    return subprocess.check_output(args, text=True).strip()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def photo_hash() -> str:
    spec = importlib.util.spec_from_file_location("stage", REPO / "scripts/stage-steve5150.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.protected_snapshot()["assets_content_sha256"]


def atomic_copy(source: Path, target: Path) -> None:
    if target.is_symlink():
        raise RuntimeError(f"Refusing symlink target: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + f".photos-{os.getpid()}.tmp")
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
    result = subprocess.run(["pgrep", "-P", str(master)], capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise RuntimeError("pgrep failed")
    return {int(line) for line in result.stdout.splitlines() if line.strip().isdigit()}


def wait_for_reload(master: int, before: set[int], timeout: float = 30.0) -> set[int]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if output("systemctl", "is-active", "steve5150-app.service") != "active":
            time.sleep(0.25)
            continue
        if master_pid() != master:
            raise RuntimeError("Gunicorn master changed unexpectedly")
        children = child_pids(master)
        if children and children != before:
            time.sleep(1)
            return children
        time.sleep(0.25)
    raise RuntimeError("Gunicorn did not load a new worker")


def expect_unauthorized(path: str) -> None:
    try:
        urllib.request.urlopen("http://127.0.0.1:5151" + path, timeout=5)
    except urllib.error.HTTPError as exc:
        if exc.code != 401:
            raise RuntimeError(f"{path} unauthenticated status was {exc.code}") from exc
    else:
        raise RuntimeError(f"{path} unexpectedly allowed unauthenticated access")


def verify_http() -> None:
    with urllib.request.urlopen("http://127.0.0.1:5151/healthz", timeout=5) as response:
        if response.status != 200:
            raise RuntimeError("healthz failed")
    with urllib.request.urlopen("http://127.0.0.1:5151/", timeout=5) as response:
        page = response.read().decode("utf-8")
    for token in (
        "Steve Settings Management Panel",
        'id="uploadCard"',
        'id="managePhotosCard"',
        'id="slideshowCard"',
        'id="scheduleCard"',
        'id="weatherCard"',
        'id="statusCard"',
    ):
        if token not in page:
            raise RuntimeError(f"Live page missing {token}")
    for path in (
        "/api/photos",
        "/api/photos/view?name=missing.jpg",
        "/api/status",
        "/api/slideshow",
        "/api/display-schedule",
        "/api/weather",
    ):
        expect_unauthorized(path)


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

    before_photos = photo_hash()

    subprocess.run(
        [
            str(ROOT / "venv/bin/python"), "-m", "py_compile",
            str(REPO / "steve5150/app.py"),
            str(REPO / "steve5150/display_schedule.py"),
            str(REPO / "steve5150/frameos_control.py"),
            str(REPO / "steve5150/weather.py"),
        ],
        check=True,
    )
    subprocess.run(
        ["/mnt/frameos/toolchains/node22/bin/node", "--check", str(REPO / "steve5150/static/steve5150.js")],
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

    before_workers = child_pids(master)
    if not before_workers:
        raise RuntimeError("Uploader has no worker")

    try:
        for source, live in FILES.items():
            atomic_copy(source, live)
        for source, live in FILES.items():
            if sha(source) != sha(live):
                raise RuntimeError(f"Installed hash mismatch for {live}")

        os.kill(master, signal.SIGHUP)
        after_workers = wait_for_reload(master, before_workers)
        verify_http()

        if photo_hash() != before_photos:
            raise RuntimeError("Photo library changed during SSMP deployment")

        print(f"master_pid={master}")
        print(f"worker_before={sorted(before_workers)}")
        print(f"worker_after={sorted(after_workers)}")
        print(f"photos_sha256={before_photos}")
        print("PASS: SSMP photo management is live without modifying any photo.")
    except Exception:
        print("ROLLBACK: restoring pre-photo-manager SSMP", flush=True)
        restore(master, backup_files)
        raise


if __name__ == "__main__":
    main()
