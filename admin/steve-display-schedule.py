#!/usr/bin/env python3
"""Apply Steve's persisted touchscreen display schedule.

This root-run oneshot intentionally has one job: decide whether Steve's
backlight should be on, then invoke the existing Creality /bin/brightness
helper with -s 1 or -s 0. It never executes input from the scene state.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

# This directory and its module are installed and owned by root. Python is
# launched with -I so the service never imports code from sonic's directories.
sys.path.insert(0, "/usr/local/libexec/steve-display-management")
from display_control import CHICAGO, atomic_json, boot_id, effective_request, load_json

SYSTEM_SCENE_ID = "51505150-5150-4515-8515-534348454455"
DEFAULT_ENABLED = True
DEFAULT_WAKE_HOUR = 7
DEFAULT_WAKE_MINUTE = 30
DEFAULT_SLEEP_HOUR = 19
DEFAULT_SLEEP_MINUTE = 30
BRIGHTNESS = Path("/usr/local/libexec/steve-brightness")
DEFAULT_SCHEDULE_FILE = Path("/srv/frameos/state/steve5150/app/display_schedule.json")
CONTROL_FILE = Path("/srv/frameos/state/steve5150/app/display_control.json")
STATUS_FILE = Path("/run/steve-display-control/status.json")


@dataclass(frozen=True)
class Schedule:
    enabled: bool = DEFAULT_ENABLED
    wake_hour: int = DEFAULT_WAKE_HOUR
    wake_minute: int = DEFAULT_WAKE_MINUTE
    sleep_hour: int = DEFAULT_SLEEP_HOUR
    sleep_minute: int = DEFAULT_SLEEP_MINUTE
    timezone: str = "America/Chicago"


def bounded_int(value: object, minimum: int, maximum: int, fallback: int) -> int:
    try:
        candidate = int(value)
    except (TypeError, ValueError):
        return fallback
    return candidate if minimum <= candidate <= maximum else fallback


def _split_time(value: object, fallback_hour: int, fallback_minute: int) -> tuple[int, int]:
    if not isinstance(value, str):
        return fallback_hour, fallback_minute
    parts = value.strip().split(":")
    if len(parts) != 2:
        return fallback_hour, fallback_minute
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError:
        return fallback_hour, fallback_minute
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return fallback_hour, fallback_minute
    return hour, minute


def load_schedule_file(path: Path) -> Schedule | None:
    if not path.is_file():
        return None
    try:
        data = load_json(path)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    enabled = data.get("enabled", DEFAULT_ENABLED)
    if not isinstance(enabled, bool):
        enabled = DEFAULT_ENABLED
    wake_hour, wake_minute = _split_time(
        data.get("wakeTime"), DEFAULT_WAKE_HOUR, DEFAULT_WAKE_MINUTE
    )
    sleep_hour, sleep_minute = _split_time(
        data.get("sleepTime"), DEFAULT_SLEEP_HOUR, DEFAULT_SLEEP_MINUTE
    )
    timezone = data.get("timezone", "America/Chicago")
    if not isinstance(timezone, str) or len(timezone) > 100 or timezone.startswith("/") or ".." in timezone:
        raise ValueError("invalid time zone")
    ZoneInfo(timezone)
    return Schedule(
        timezone=timezone,
        enabled=enabled,
        wake_hour=wake_hour,
        wake_minute=wake_minute,
        sleep_hour=sleep_hour,
        sleep_minute=sleep_minute,
    )


def load_legacy_scene_schedule(release: Path) -> Schedule:
    path = release / "state" / f"scene-{SYSTEM_SCENE_ID}.json"
    if not path.is_file():
        return Schedule()
    try:
        data = load_json(path)
    except (OSError, json.JSONDecodeError):
        return Schedule()
    if not isinstance(data, dict):
        return Schedule()
    enabled = data.get("scheduleEnabled", DEFAULT_ENABLED)
    if not isinstance(enabled, bool):
        enabled = DEFAULT_ENABLED
    return Schedule(
        enabled=enabled,
        wake_hour=bounded_int(data.get("wakeHour"), 0, 23, DEFAULT_WAKE_HOUR),
        wake_minute=bounded_int(data.get("wakeMinute"), 0, 59, DEFAULT_WAKE_MINUTE),
        sleep_hour=bounded_int(data.get("sleepHour"), 0, 23, DEFAULT_SLEEP_HOUR),
        sleep_minute=bounded_int(data.get("sleepMinute"), 0, 59, DEFAULT_SLEEP_MINUTE),
    )


def load_schedule(release: Path, schedule_file: Path = DEFAULT_SCHEDULE_FILE) -> Schedule:
    return load_schedule_file(schedule_file) or load_legacy_scene_schedule(release)


def should_be_awake(schedule: Schedule, now: dt.datetime) -> bool | None:
    if not schedule.enabled:
        return None
    current = now.hour * 60 + now.minute
    wake = schedule.wake_hour * 60 + schedule.wake_minute
    sleep = schedule.sleep_hour * 60 + schedule.sleep_minute
    if wake == sleep:
        return True
    if wake < sleep:
        return wake <= current < sleep
    return current >= wake or current < sleep


def apply_display(on: bool, *, dry_run: bool = False) -> None:
    command = [str(BRIGHTNESS), "-s", "1" if on else "0"]
    if dry_run:
        print("command=" + " ".join(command))
        return
    if not BRIGHTNESS.is_file():
        raise SystemExit(f"Missing required helper: {BRIGHTNESS}")
    subprocess.run(command, check=True, timeout=10)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", default="/srv/frameos/current")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--now", help="ISO local time override for tests")
    parser.add_argument("--schedule-file", default=str(DEFAULT_SCHEDULE_FILE))
    args = parser.parse_args()

    release = Path(args.release).resolve(strict=True)
    schedule = load_schedule(release, Path(args.schedule_file))
    zone = ZoneInfo(schedule.timezone)
    now = dt.datetime.fromisoformat(args.now) if args.now else dt.datetime.now(zone)
    if now.tzinfo is None:
        now = now.replace(tzinfo=zone)
    now = now.astimezone(zone)
    desired = should_be_awake(schedule, now)
    schedule_data = {"enabled": schedule.enabled,
                     "wakeTime": f"{schedule.wake_hour:02d}:{schedule.wake_minute:02d}",
                     "sleepTime": f"{schedule.sleep_hour:02d}:{schedule.sleep_minute:02d}", "timezone": schedule.timezone}
    boot = boot_id()
    mode, expiry, identifier = effective_request(load_json(CONTROL_FILE), schedule_data,
                                                now=int(now.timestamp()), boot=boot)
    if mode != "auto":
        desired = mode == "awake"

    print(
        "schedule_enabled={} wake={:02d}:{:02d} sleep={:02d}:{:02d} now={:%H:%M}".format(
            schedule.enabled,
            schedule.wake_hour,
            schedule.wake_minute,
            schedule.sleep_hour,
            schedule.sleep_minute,
            now,
        )
    )
    print("override=" + mode)
    status = {"capabilityVersion": 2, "timezone": schedule.timezone, "bootId": boot, "mode": mode,
              "overrideUntil": expiry, "requestId": identifier,
              "screenAwake": desired, "updatedAt": int(time.time()), "applied": True, "error": None}
    try:
        if desired is None:
            print("result=disabled")
        else:
            print("result=" + ("awake" if desired else "asleep"))
            apply_display(desired, dry_run=args.dry_run)
    except (OSError, subprocess.SubprocessError, SystemExit):
        status.update(applied=False, error="brightness_failed", screenAwake=None)
        if not args.dry_run:
            atomic_json(STATUS_FILE, status, mode=0o644)
        raise
    if not args.dry_run:
        atomic_json(STATUS_FILE, status, mode=0o644)


if __name__ == "__main__":
    main()
