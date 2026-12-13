"""Data-only display requests shared by SSMP and the root-owned scheduler."""
from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
import time
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

CHICAGO = ZoneInfo("America/Chicago")
MODES = {"awake", "asleep", "auto"}


def boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def next_boundary(schedule: dict, issued: int) -> int | None:
    if not schedule["enabled"] or schedule["wakeTime"] == schedule["sleepTime"]:
        return None
    zone = ZoneInfo(schedule.get("timezone", "America/Chicago"))
    local = dt.datetime.fromtimestamp(issued, zone)
    candidates = []
    for day in range(3):
        date = local.date() + dt.timedelta(days=day)
        for value in (schedule["wakeTime"], schedule["sleepTime"]):
            hour, minute = map(int, value.split(":"))
            for fold in (0, 1):
                candidate = dt.datetime.combine(date, dt.time(hour, minute), zone).replace(fold=fold)
                timestamp = int(candidate.timestamp())
                actual = dt.datetime.fromtimestamp(timestamp, zone)
                if (actual.hour, actual.minute) == (hour, minute) and timestamp > issued:
                    candidates.append(timestamp)
    return min(candidates)


def make_request(mode: str, schedule: dict, *, now: int | None = None, boot: str | None = None) -> dict:
    if mode not in MODES:
        raise ValueError("invalid display action")
    issued = int(time.time()) if now is None else now
    schedule = dict(schedule)
    if schedule.get("timezone") == "America/Chicago":
        schedule.pop("timezone")
    return {"version": 1, "requestId": str(uuid.uuid4()), "mode": mode,
            "issuedAt": issued, "bootId": boot_id() if boot is None else boot,
            "schedule": schedule}


def load_json(path: str | Path) -> dict | None:
    try:
        with Path(path).open("rb") as handle:
            data = handle.read(16385)
        if len(data) > 16384:
            return None
        value = json.loads(data)
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def atomic_json(path: str | Path, value: dict, *, mode: int = 0o600) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=target.name + ".", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(name, mode)
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)


def effective_request(request: dict | None, schedule: dict, *, now: int, boot: str) -> tuple[str, int | None, str | None]:
    if not request or request.get("version") != 1 or request.get("bootId") != boot:
        return "auto", None, None
    mode, issued, identifier = request.get("mode"), request.get("issuedAt"), request.get("requestId")
    if not isinstance(mode, str) or mode not in MODES or type(issued) is not int or issued < 0 or issued > now + 30:
        return "auto", None, None
    try:
        uuid.UUID(identifier)
    except (ValueError, TypeError, AttributeError):
        return "auto", None, None
    if mode == "auto":
        return "auto", None, identifier
    # Editing the saved schedule or rebooting ends a manual override.
    requested = request.get("schedule")
    if not isinstance(requested, dict) or {**requested, "timezone": requested.get("timezone", "America/Chicago")} != {**schedule, "timezone": schedule.get("timezone", "America/Chicago")}:
        return "auto", None, identifier
    try:
        expiry = next_boundary(schedule, issued)
    except (ValueError, OverflowError, OSError):
        return "auto", None, identifier
    if expiry is not None and now >= expiry:
        return "auto", expiry, identifier
    return mode, expiry, identifier


def status_payload(path: str | Path, *, now: int | None = None, boot: str | None = None) -> dict:
    now = int(time.time()) if now is None else now
    boot = boot_id() if boot is None else boot
    status = load_json(path) or {}
    timestamp = status.get("updatedAt")
    ready = (status.get("capabilityVersion") in (1, 2) and status.get("bootId") == boot
             and type(timestamp) is int and 0 <= now - timestamp <= 150)
    return {"timezoneSupported": ready and status.get("capabilityVersion") == 2,
            "timezone": status.get("timezone", "America/Chicago") if ready else "America/Chicago",
            "ready": ready, "mode": status.get("mode", "auto") if ready else "auto",
            "screenAwake": status.get("screenAwake") if ready else None,
            "overrideUntil": status.get("overrideUntil") if ready else None,
            "requestId": status.get("requestId") if ready else None,
            "applied": status.get("applied") is True if ready else False,
            "error": status.get("error") if ready else None}
