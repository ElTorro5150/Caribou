from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_WAKE = "07:30"
DEFAULT_SLEEP = "19:30"


@dataclass(frozen=True)
class DisplaySchedule:
    enabled: bool = True
    wake_time: str = DEFAULT_WAKE
    sleep_time: str = DEFAULT_SLEEP
    timezone: str = "America/Chicago"


def parse_time(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("time must be a string")
    text = value.strip()
    parts = text.split(":")
    if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 2:
        raise ValueError("time must use HH:MM")
    if not (parts[0].isdigit() and parts[1].isdigit()):
        raise ValueError("time must use HH:MM")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("time is out of range")
    return f"{hour:02d}:{minute:02d}"


def schedule_from_json(data: object) -> DisplaySchedule:
    if data is None:
        return DisplaySchedule()
    if not isinstance(data, dict):
        raise ValueError("schedule must be an object")
    enabled = data.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be boolean")
    timezone = data.get("timezone", "America/Chicago")
    if not isinstance(timezone, str) or len(timezone) > 100 or timezone.startswith("/") or ".." in timezone:
        raise ValueError("invalid time zone")
    try:
        ZoneInfo(timezone)
    except (KeyError, ValueError) as exc:
        raise ValueError("invalid time zone") from exc
    return DisplaySchedule(
        timezone=timezone,
        enabled=enabled,
        wake_time=parse_time(data.get("wakeTime", DEFAULT_WAKE)),
        sleep_time=parse_time(data.get("sleepTime", DEFAULT_SLEEP)),
    )


def load_schedule(path: str | Path) -> DisplaySchedule:
    target = Path(path)
    if not target.exists():
        return DisplaySchedule()
    data = json.loads(target.read_text(encoding="utf-8"))
    return schedule_from_json(data)


def save_schedule(path: str | Path, schedule: DisplaySchedule) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    payload = {
        "enabled": schedule.enabled,
        "wakeTime": schedule.wake_time,
        "sleepTime": schedule.sleep_time,
        "timezone": schedule.timezone,
    }
    fd, temporary_name = tempfile.mkstemp(
        prefix=target.name + ".",
        suffix=".tmp",
        dir=target.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


def as_api(schedule: DisplaySchedule) -> dict[str, object]:
    return {
        "enabled": schedule.enabled,
        "wakeTime": schedule.wake_time,
        "sleepTime": schedule.sleep_time,
        "timezone": schedule.timezone,
    }
