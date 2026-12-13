#!/usr/bin/env python3
"""Interactively replace Steve's FrameOS admin password without exposing it to CI/chat."""

from __future__ import annotations

import getpass
import http.client
import json
import os
from pathlib import Path
import pwd
import tempfile
import time

MIN_LENGTH = 16
FRAMEOS_PORT = 8787


def atomic_write(path: Path, data: bytes, mode: int) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".admin-hardening.", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        os.fchmod(fd, mode & 0o777)
        with os.fdopen(fd, "wb", closefd=True) as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        dir_fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def login_probe(username: str, password: str) -> tuple[int, str]:
    body = json.dumps({"username": username, "password": password}).encode()
    conn = http.client.HTTPConnection("127.0.0.1", FRAMEOS_PORT, timeout=5)
    try:
        conn.request(
            "POST",
            "/api/admin/login",
            body=body,
            headers={"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        payload = response.read().decode("utf-8", "replace")
        cookie = response.getheader("Set-Cookie") or ""
        if response.status == 200 and "frame_admin_session=" in cookie:
            # Immediately clear the throwaway verification session.
            session_cookie = cookie.split(";", 1)[0]
            conn.close()
            conn = http.client.HTTPConnection("127.0.0.1", FRAMEOS_PORT, timeout=5)
            conn.request("POST", "/api/admin/logout", body=b"{}", headers={
                "Content-Type": "application/json",
                "Cookie": session_cookie,
            })
            logout = conn.getresponse()
            logout.read()
            if logout.status != 200:
                return response.status, "login succeeded but verification logout failed"
            return response.status, "ok"
        return response.status, payload
    finally:
        conn.close()


def main() -> None:
    if pwd.getpwuid(os.getuid()).pw_name != "sonic":
        raise SystemExit("Run this as the existing sonic account; do not use sudo.")

    release = Path("/srv/frameos/current").resolve(strict=True)
    frame_json = release / "frame.json"
    if not frame_json.is_file():
        raise SystemExit(f"Missing {frame_json}")

    st = frame_json.stat()
    if st.st_uid != os.getuid():
        raise SystemExit(f"{frame_json} is not owned by sonic; stop and review.")

    original = frame_json.read_bytes()
    config = json.loads(original)
    auth = config.get("frameAdminAuth") or {}
    if not auth.get("enabled"):
        raise SystemExit("FrameOS admin authentication is not enabled; stop and review.")

    username = str(auth.get("user") or "")
    if not username:
        raise SystemExit("FrameOS admin username is blank; stop and review.")

    old_length = len(str(auth.get("pass") or ""))
    print(f"FrameOS release: {release}")
    print(f"Admin username: {username}")
    print(f"Current password length: {old_length}")
    print()
    print(f"Enter a new admin password of at least {MIN_LENGTH} characters.")
    print("The password is read with terminal echo disabled and is never printed or logged.")

    first = getpass.getpass("New FrameOS admin password: ")
    if len(first) < MIN_LENGTH:
        raise SystemExit(f"Password must be at least {MIN_LENGTH} characters.")
    if first == username:
        raise SystemExit("Password must not equal the admin username.")
    second = getpass.getpass("Confirm new FrameOS admin password: ")
    if first != second:
        raise SystemExit("Passwords did not match; no changes made.")

    updated = json.loads(original)
    updated.setdefault("frameAdminAuth", {})
    updated["frameAdminAuth"]["enabled"] = True
    updated["frameAdminAuth"]["user"] = username
    updated["frameAdminAuth"]["pass"] = first
    payload = (json.dumps(updated, indent=2) + "\n").encode()

    if payload == original:
        raise SystemExit("New configuration is identical to the current one; no changes made.")

    mode = st.st_mode
    try:
        atomic_write(frame_json, payload, mode)
        # Auth reads frame.json by mtime/size; no FrameOS restart is required.
        time.sleep(0.5)
        status, detail = login_probe(username, first)
        if status != 200 or detail != "ok":
            raise RuntimeError(f"new credential verification failed: HTTP {status} {detail}")
    except Exception:
        atomic_write(frame_json, original, mode)
        raise

    print()
    print(f"PASS: FrameOS admin password changed and verified locally (length={len(first)}).")
    print("Existing signed admin sessions are invalidated by the credential change.")
    print("FrameOS was not restarted and no sudo access was added.")


if __name__ == "__main__":
    main()
