#!/usr/bin/env python3
"""Stage Steve native-resolution upload preprocessing without restarting services."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path("/srv/frameos/steve5150")
APP = ROOT / "app/steve5150"
VENV = ROOT / "venv"
REPO = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "NATIVE-UPLOAD-STAGED.json"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_copy(source: Path, target: Path) -> None:
    if target.is_symlink():
        raise RuntimeError(f"Refusing symlink target: {target}")
    pending = target.with_name(target.name + ".native-pending")
    pending.unlink(missing_ok=True)
    shutil.copyfile(source, pending)
    os.chmod(pending, 0o600)
    os.replace(pending, target)


def main() -> None:
    if os.geteuid() == 0:
        raise RuntimeError("Run as sonic, not root")

    service = subprocess.check_output(
        ["systemctl", "is-active", "steve5150-app.service"], text=True
    ).strip()
    if service != "active":
        raise RuntimeError("Uploader service must be active before staging")

    app_pid = int(subprocess.check_output(
        ["systemctl", "show", "steve5150-app.service", "-p", "MainPID", "--value"],
        text=True,
    ).strip())
    if app_pid <= 0:
        raise RuntimeError("Uploader has no running PID")

    converter = Path("/srv/frameos/tools/heif-convert")
    if not converter.is_file() or not os.access(converter, os.X_OK):
        raise RuntimeError("HEIC converter is missing")
    namespaced_converter = Path(f"/proc/{app_pid}/root/srv/frameos/tools/heif-convert")
    if not namespaced_converter.is_file():
        raise RuntimeError("Uploader sandbox cannot see HEIC converter")

    before = {
        "uploads": sha(APP / "uploads.py"),
        "app_pid": app_pid,
        "frameos_pid": int(subprocess.check_output(
            ["systemctl", "show", "frameos.service", "-p", "MainPID", "--value"],
            text=True,
        ).strip()),
    }

    subprocess.run(
        [str(VENV / "bin/python"), "-m", "pip", "install",
         "--disable-pip-version-check", "--no-input", "Pillow==11.3.0"],
        check=True,
    )
    subprocess.run([str(VENV / "bin/python"), "-m", "pip", "check"], check=True)

    backup = ROOT / "reviewed/uploads.py.before-native-display"
    current_uploads = (APP / "uploads.py").read_bytes()
    desired_uploads = (REPO / "steve5150/uploads.py").read_bytes()
    if backup.exists():
        if current_uploads not in {backup.read_bytes(), desired_uploads}:
            raise RuntimeError("Current uploads.py is neither the saved baseline nor the reviewed native version")
    else:
        shutil.copyfile(APP / "uploads.py", backup)
        os.chmod(backup, 0o600)

    atomic_copy(REPO / "steve5150/image_optimize.py", APP / "image_optimize.py")
    atomic_copy(REPO / "steve5150/uploads.py", APP / "uploads.py")
    atomic_copy(REPO / "steve5150/requirements.txt", APP / "requirements.txt")

    subprocess.run(
        [str(VENV / "bin/python"), "-m", "py_compile",
         str(APP / "image_optimize.py"), str(APP / "uploads.py")],
        check=True,
    )

    # The running Gunicorn worker must still be the old PID: staging must not
    # silently reload production before Dave performs the explicit restart.
    after_pid = int(subprocess.check_output(
        ["systemctl", "show", "steve5150-app.service", "-p", "MainPID", "--value"],
        text=True,
    ).strip())
    if after_pid != app_pid:
        raise RuntimeError("Uploader restarted unexpectedly during staging")

    frameos_pid = int(subprocess.check_output(
        ["systemctl", "show", "frameos.service", "-p", "MainPID", "--value"],
        text=True,
    ).strip())
    if frameos_pid != before["frameos_pid"]:
        raise RuntimeError("FrameOS changed during uploader staging")

    report = {
        "source_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "app_pid_before_restart": app_pid,
        "restart_required": True,
        "pillow": subprocess.check_output(
            [str(VENV / "bin/python"), "-c", "import PIL; print(PIL.__version__)"],
            text=True,
        ).strip(),
        "uploads_before_sha256": before["uploads"],
        "uploads_after_sha256": sha(APP / "uploads.py"),
        "optimizer_sha256": sha(APP / "image_optimize.py"),
        "frameos_pid_preserved": frameos_pid,
    }
    MANIFEST.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    os.chmod(MANIFEST, 0o600)
    print(json.dumps(report, indent=2))
    print("READY: native-resolution uploader staged. steve5150-app.service restart is required.")


if __name__ == "__main__":
    main()
