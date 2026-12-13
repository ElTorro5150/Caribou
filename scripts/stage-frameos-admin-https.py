#!/usr/bin/env python3
"""Stage the hardened Caddy admin endpoint without restarting any service."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import tempfile

REPO = Path(__file__).resolve().parents[1]
INSTALL = Path("/srv/frameos/steve5150")
CADDY = INSTALL / "bin/caddy"
LIVE = INSTALL / "Caddyfile"
BACKUP = INSTALL / "Caddyfile.pre-admin-hardening"
SOURCE = REPO / "deploy/steve5150/Caddyfile"
DATA = Path("/srv/frameos/state/steve5150/caddy-data")
CONFIG = Path("/srv/frameos/state/steve5150/caddy-config")


def output(*args: str) -> str:
    return subprocess.check_output(args, text=True).strip()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_copy(source: Path, destination: Path) -> None:
    fd, name = tempfile.mkstemp(prefix=destination.name + ".stage.", dir=str(destination.parent))
    tmp = Path(name)
    os.close(fd)
    try:
        shutil.copy2(source, tmp)
        os.chmod(tmp, 0o600)
        os.replace(tmp, destination)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def main() -> None:
    if pwd.getpwuid(os.getuid()).pw_name != "sonic":
        raise SystemExit("Run as sonic; do not use sudo.")
    if output("systemctl", "is-active", "frameos.service") != "active":
        raise SystemExit("FrameOS is not active.")
    if output("systemctl", "is-active", "steve5150-caddy.service") != "active":
        raise SystemExit("Steve Caddy is not active.")
    if not CADDY.is_file() or not os.access(CADDY, os.X_OK):
        raise SystemExit("Caddy binary missing.")
    if not SOURCE.is_file() or not LIVE.is_file():
        raise SystemExit("Caddyfile source/live file missing.")

    text = SOURCE.read_text(encoding="utf-8")
    required = (
        "steve.local:5150",
        "reverse_proxy 127.0.0.1:5151",
        "steve.local:8443",
        "reverse_proxy 127.0.0.1:8787",
    )
    for token in required:
        if token not in text:
            raise SystemExit(f"Candidate Caddyfile missing {token!r}")

    listeners = output("ss", "-H", "-ltn")
    if any(line.split()[3].endswith(":8443") for line in listeners.splitlines()):
        raise SystemExit("Port 8443 is already in use; stop and review.")

    env = os.environ.copy()
    env["XDG_DATA_HOME"] = str(DATA)
    env["XDG_CONFIG_HOME"] = str(CONFIG)
    subprocess.run(
        [str(CADDY), "validate", "--config", str(SOURCE), "--adapter", "caddyfile"],
        check=True,
        env=env,
    )

    if BACKUP.exists():
        if BACKUP.is_symlink():
            raise SystemExit("Refusing symlinked Caddyfile backup.")
    else:
        atomic_copy(LIVE, BACKUP)

    before = sha(LIVE)
    atomic_copy(SOURCE, LIVE)
    after = sha(LIVE)

    # Staging must not reload/restart Caddy. The running listener remains only 5150.
    if output("systemctl", "is-active", "steve5150-caddy.service") != "active":
        raise SystemExit("Caddy changed state unexpectedly during staging.")
    current_listeners = output("ss", "-H", "-ltn")
    if not any(line.split()[3].endswith(":5150") for line in current_listeners.splitlines()):
        raise SystemExit("Existing 5150 listener disappeared unexpectedly.")
    if any(line.split()[3].endswith(":8443") for line in current_listeners.splitlines()):
        raise SystemExit("8443 became live during staging; no reload was expected.")

    print(f"live_before_sha256={before}")
    print(f"staged_sha256={after}")
    print(f"backup_sha256={sha(BACKUP)}")
    print("PASS: hardened Caddyfile staged only; running service was not restarted.")
    print("Activation requires: sudo systemctl restart steve5150-caddy.service")


if __name__ == "__main__":
    main()
