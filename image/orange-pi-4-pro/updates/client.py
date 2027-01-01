"""Local update controls. Only the frame menu may write the root-owned queue."""
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time
from zoneinfo import ZoneInfo

ROOT = Path("/var/lib/caribou-updates")
SCHEDULE = Path("/var/lib/steveos-ssmp/display_schedule.json")
LOCAL = Path("/etc/localtime")
READY = Path("/var/lib/steveos/owner-ready")
PENDING = Path("/var/lib/steveos-first-run/pending")
REBOOT = Path("/run/reboot-required")
STATES = {"idle", "queued", "checking", "installing", "pending", "current", "scheduled",
          "review", "error", "reboot", "unavailable"}


def read(path, fallback=None):
    # The panel account writes its own schedule. Never follow links or block on a FIFO.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return fallback
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 8192:
            raise ValueError("Invalid update data.")
        value = json.loads(f.read(8193))
    if not isinstance(value, dict):
        raise ValueError("Invalid update data.")
    return value


def save(path, value, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(json.dumps(value, sort_keys=True, allow_nan=False).encode("ascii") + b"\n")
            os.fchmod(f.fileno(), mode)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
        fd = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def transaction():
    import fcntl
    info = ROOT.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid or info.st_mode & 0o022:
        raise ValueError("Update storage needs attention.")
    fd = os.open(ROOT / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def settings():
    try:
        data = read(SCHEDULE) or {}
        key = data.get("timezone")
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_+/-]{1,100}", key):
            raise ValueError
        zone = ZoneInfo(key)
        wake, sleep = data.get("wakeTime"), data.get("sleepTime")
        if (data.get("enabled") is True and wake != sleep and
                all(isinstance(t, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t)
                    for t in (wake, sleep))):
            return zone, (sleep, wake)
        return zone, None
    except (ValueError, KeyError, OSError):
        with LOCAL.open("rb") as f:
            return ZoneInfo.from_file(f), None


def wall_time(value, zone):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", value):
        raise ValueError("Use YYYY-MM-DD and 24-hour time.")
    try:
        naive = datetime.fromisoformat(value)
        matches = {int(naive.replace(tzinfo=zone, fold=i).timestamp()) for i in (0, 1)}
        matches = {t for t in matches if datetime.fromtimestamp(t, zone).replace(tzinfo=None) == naive}
    except (ValueError, OverflowError, OSError):
        matches = set()
    if len(matches) != 1:
        raise ValueError("Choose a valid time outside a clock change.")
    return matches.pop()


def stamp(t, zone):
    return datetime.fromtimestamp(t, zone).strftime("%Y-%m-%d %H:%M") if t else ""


def public(state, message, attention=False, available=0, lastCheck="", nextRun="", rebootRequired=False):
    return dict(state=state, message=message, attention=attention, available=available,
                lastCheck=lastCheck, nextRun=nextRun, rebootRequired=rebootRequired)


def status():
    try:
        out = read(ROOT / "status.json")
        if out is None:
            return public("idle", "Waiting for the first security check.")
        if (out["state"] not in STATES or type(out["available"]) is not int or out["available"] < 0
                or any(type(out[k]) is not bool for k in ("attention", "rebootRequired"))
                or any(not isinstance(out[k], str) or len(out[k]) > 200
                       for k in ("message", "lastCheck", "nextRun"))):
            raise ValueError
        return public(**out)
    except (KeyError, OSError, TypeError, ValueError):
        return public("unavailable", "Cannot read security status.", True)


def enqueue(data, action, when, now, zone):
    if action not in ("check", "now", "schedule") or (action != "schedule" and when is not None):
        raise ValueError("Unknown update request.")
    if data.get("job"):
        raise ValueError("An update request is already queued.")
    if action == "schedule":
        due = wall_time(when, zone)
        if not 60 <= due - now <= 30 * 86400:
            raise ValueError("Pick a time at least one minute and at most 30 days ahead.")
        data.update(due=due, local=when, retry=0, failures=0, error="", decision=False)
    else:
        data.update(job=action, requested=now, retry=0)
        if action == "now":
            data.update(due=0, local="", decision=False)


def request(action, when=None):
    try:
        if not READY.is_file() or PENDING.exists():
            raise ValueError("Finish frame setup first.")
        with transaction():
            zone, _ = settings()
            data = read(ROOT / "state.json", {})
            enqueue(data, action, when, int(time.time()), zone)
            out = status()
            if action == "schedule":
                out.update(state="scheduled", nextRun=stamp(data["due"], zone),
                           attention=out["rebootRequired"], message="Security update scheduled.")
            else:
                out.update(state="queued", message="Update queued." if action == "now" else "Check queued.")
            save(ROOT / "state.json", data)
            save(ROOT / "status.json", out, 0o644)
    except BlockingIOError:
        raise ValueError("A check or install is already running.") from None
    except (OSError, KeyError, TypeError):
        raise ValueError("Update service unavailable. Try again later.") from None
    # A timer also handles requests if systemd is briefly unavailable.
    if action != "schedule":
        try:
            subprocess.run(["/usr/bin/systemctl", "--no-block", "start", "caribou-updates.service"],
                           timeout=2, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return out
