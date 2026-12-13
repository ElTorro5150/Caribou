#!/usr/bin/env python3
"""Bind Steve's FrameOS plain HTTP listener to loopback with automatic rollback."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import signal
import subprocess
import tempfile
import time

INSTALL_ROOT = Path("/srv/frameos")
SLIDESHOW_ID = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
MENU_ID = "4607bd7e-9825-5284-be7d-5e51f4815345"
QR_ID = "51505150-5150-4515-8515-515051505150"
EXPECTED_SCENES = {SLIDESHOW_ID, MENU_ID, QR_ID}


def output(*args: str) -> str:
    return subprocess.check_output(args, text=True).strip()


def run(*args: str, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_write(path: Path, data: bytes, mode: int) -> None:
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".hardening.", dir=str(path.parent))
    temp = Path(temp_name)
    try:
        os.fchmod(fd, mode & 0o777)
        with os.fdopen(fd, "wb", closefd=True) as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
        dir_fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def frameos_pid() -> int:
    value = output("systemctl", "show", "frameos.service", "-p", "MainPID", "--value")
    pid = int(value or "0")
    if pid <= 0:
        raise RuntimeError("FrameOS MainPID is invalid")
    return pid


def restart_frameos(expected_exe: Path) -> tuple[int, int]:
    old = frameos_pid()
    if Path(f"/proc/{old}/exe").resolve() != expected_exe:
        raise RuntimeError("Running FrameOS executable does not match current release")
    os.kill(old, signal.SIGTERM)
    deadline = time.time() + 45
    while time.time() < deadline:
        try:
            if output("systemctl", "is-active", "frameos.service") == "active":
                new = frameos_pid()
                if new != old and Path(f"/proc/{new}/exe").resolve() == expected_exe:
                    time.sleep(1.5)
                    return old, new
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError("FrameOS did not restart cleanly")


def listener_addresses(port: int) -> list[str]:
    lines = output("ss", "-H", "-ltn").splitlines()
    return [line.split()[3] for line in lines if line.split()[3].endswith(f":{port}")]


def curl_code(url: str, *, cacert: Path | None = None, resolve: str | None = None) -> str:
    cmd = ["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "8", "--noproxy", "*"]
    if cacert:
        cmd += ["--cacert", str(cacert)]
    if resolve:
        cmd += ["--resolve", resolve]
    cmd.append(url)
    return output(*cmd)


def main() -> None:
    if pwd.getpwuid(os.getuid()).pw_name != "sonic":
        raise RuntimeError("Must run as sonic; no sudo.")
    if output("systemctl", "is-active", "frameos.service") != "active":
        raise RuntimeError("FrameOS must be active")
    if output("systemctl", "is-active", "steve5150-caddy.service") != "active":
        raise RuntimeError("Caddy must be active")

    release = Path("/srv/frameos/current").resolve(strict=True)
    frame_json = release / "frame.json"
    scenes_json = release / "scenes.json"
    exe = release / "frameos"
    if not (frame_json.is_file() and scenes_json.is_file() and exe.is_file()):
        raise RuntimeError("Current release is incomplete")

    ca = Path("/srv/frameos/state/steve5150/caddy-data/caddy/pki/authorities/local/root.crt")
    if not ca.is_file():
        raise RuntimeError("Trusted Caddy CA missing")

    # Require the hardened HTTPS admin path to be live before hiding LAN HTTP.
    if curl_code(
        "https://steve.local:8443/api/admin/session",
        cacert=ca,
        resolve="steve.local:8443:127.0.0.1",
    ) != "200":
        raise RuntimeError("HTTPS admin proxy on 8443 is not healthy")

    before_listeners = listener_addresses(8787)
    if before_listeners not in (["0.0.0.0:8787"], ["*:8787"]):
        raise RuntimeError(f"Unexpected pre-hardening 8787 listener: {before_listeners}")

    original = frame_json.read_bytes()
    st = frame_json.stat()
    config = json.loads(original)
    if config.get("framePort") != 8787:
        raise RuntimeError("Unexpected FrameOS admin port")
    if config.get("bindHost") not in ("", None):
        raise RuntimeError(f"bindHost already set to {config.get('bindHost')!r}; stop and review")

    scenes_hash = sha256(scenes_json)
    assets_marker = Path("/srv/assets")
    if not assets_marker.is_dir():
        raise RuntimeError("Photo library missing")

    updated = json.loads(original)
    updated["bindHost"] = "127.0.0.1"
    payload = (json.dumps(updated, indent=2) + "\n").encode()

    backup = release / "frame.json.pre-admin-loopback"
    if backup.exists() and backup.is_symlink():
        raise RuntimeError("Refusing symlinked frame.json backup")
    if not backup.exists():
        shutil.copy2(frame_json, backup)

    installed = False
    try:
        atomic_write(frame_json, payload, st.st_mode)
        installed = True
        old_pid, new_pid = restart_frameos(exe)

        listeners = listener_addresses(8787)
        if listeners != ["127.0.0.1:8787"]:
            raise RuntimeError(f"8787 is not loopback-only after restart: {listeners}")

        if curl_code("http://127.0.0.1:8787/api/admin/session") != "200":
            raise RuntimeError("Loopback FrameOS admin session endpoint failed")
        if curl_code(
            "https://steve.local:8443/api/admin/session",
            cacert=ca,
            resolve="steve.local:8443:127.0.0.1",
        ) != "200":
            raise RuntimeError("HTTPS admin proxy failed after loopback binding")
        if curl_code(
            "https://steve.local:5150/healthz",
            cacert=ca,
            resolve="steve.local:5150:127.0.0.1",
        ) != "200":
            raise RuntimeError("5150 uploader health failed after hardening")

        if output("systemctl", "is-active", "frameos.service") != "active":
            raise RuntimeError("FrameOS not active")
        if output("systemctl", "is-active", "steve5150-caddy.service") != "active":
            raise RuntimeError("Caddy not active")
        if sha256(scenes_json) != scenes_hash:
            raise RuntimeError("Touchscreen scenes changed unexpectedly")
        if not assets_marker.is_dir():
            raise RuntimeError("Photo library unavailable")

        print(f"frameos_restart={old_pid}->{new_pid}")
        print(f"frame_json_backup={backup}")
        print("8787_listener=127.0.0.1:8787")
        print("PASS: FrameOS plain HTTP admin is loopback-only; HTTPS :8443 and uploader :5150 remain healthy.")
    except Exception:
        if installed:
            print("ROLLBACK: restoring original frame.json", flush=True)
            atomic_write(frame_json, original, st.st_mode)
            try:
                restart_frameos(exe)
            except Exception as rollback_error:
                print(f"ROLLBACK RESTART ERROR: {rollback_error}", flush=True)
        raise


if __name__ == "__main__":
    main()
