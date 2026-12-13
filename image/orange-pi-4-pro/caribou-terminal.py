"""Local, password-protected console for an owner-configured Orange Pi."""
from pathlib import Path
import fcntl
import os
import subprocess
import sys
import time

FRAME = "steveos-frameos-smoke.service"
CLAIM = Path("/run/caribou-terminal/display-claimed")
PORTAL = Path("/run/steveos-portal/display-claimed")
OWNER = Path("/var/lib/steveos/owner-ready")
FIRST_RUN = Path("/var/lib/steveos-first-run/pending")
ACTIVE = Path("/sys/class/tty/tty0/active")
VT_ACTIVATE = 0x5606
KDSETMODE = 0x4B3A
KD_TEXT = 0


def ctl(*args, check=True):
    return subprocess.run(["/usr/bin/systemctl", *args], text=True,
                          capture_output=True, timeout=18, check=check).stdout.strip()


def activate(number):
    with open("/dev/tty0", "rb", buffering=0) as console:
        fcntl.ioctl(console, VT_ACTIVATE, number)
    for _ in range(40):
        if ACTIVE.read_text().strip() == f"tty{number}":
            return
        time.sleep(0.05)
    raise RuntimeError("Console did not switch")


def open_login():
    if not OWNER.is_file() or FIRST_RUN.exists() or PORTAL.exists():
        return
    if ACTIVE.read_text().strip() != "tty1" or os.ttyname(0) != "/dev/tty8":
        return
    if ctl("is-active", FRAME, check=False) != "active":
        return
    if ctl("is-active", "steveos-portal.service", check=False) in ("active", "activating", "deactivating"):
        return
    if Path("/var/lib/caribou-restore/request").exists():
        return
    # Let the menu reply complete before releasing the framebuffer and evdev.
    CLAIM.touch(mode=0o600, exist_ok=False)
    time.sleep(0.35)
    ctl("stop", FRAME)
    if ctl("is-active", FRAME, check=False) != "inactive":
        raise RuntimeError("FrameOS still owns the keyboard")
    fcntl.ioctl(0, KDSETMODE, KD_TEXT)
    activate(8)
    os.write(1, b"\x1b[0m\x1b[2J\x1b[H\x1b[?25hCaribou Terminal\r\n\r\n"
                b"Sign in as steve with your frame password. Typing is hidden.\r\n"
                b"Type exit after signing in to return to the slideshow.\r\n"
                b"Without a login, the slideshow resumes in 60 seconds.\r\n\r\n")
    # Use the system's login and PAM stack. Do not read credentials in Python.
    os.execv("/bin/login", ["login", "steve"])


def return_to_frame():
    if not CLAIM.is_file():
        return
    try:
        if ctl("is-system-running", check=False) == "stopping":
            return
        try:
            activate(1)
        finally:
            CLAIM.unlink(missing_ok=True)
            if not PORTAL.exists() and OWNER.is_file():
                ctl("--no-block", "start", FRAME)
    finally:
        CLAIM.unlink(missing_ok=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["open"]:
        try:
            open_login()
        except Exception:
            # A failure here is distinct from a normal failed or cancelled login.
            raise SystemExit(70)
    elif sys.argv[1:] == ["cleanup"]:
        return_to_frame()
    else:
        raise SystemExit(64)
