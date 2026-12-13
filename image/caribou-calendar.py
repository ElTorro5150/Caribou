"""Read the normalized agenda snapshot produced by calendar providers.

Writers publish schema 1 with an events array. Each expanded occurrence has a
source, id, title, start and end. Timed events use ISO 8601 offsets. All-day
events use calendar dates with an exclusive end. Adapters handle recurrence,
cancellations, authentication, and sync before atomically publishing a snapshot.
"""
import datetime as dt
import json
from pathlib import Path

AGENDA = Path("/var/lib/steveos-ssmp/calendar.json")
MAX_BYTES = 8 * 1024 * 1024
MAX_EVENTS = 1000


def read_agenda(zone, *, now=None, path=AGENDA):
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(zone)
    today = now.date()
    until = today + dt.timedelta(days=7)
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Agenda snapshot is too large")
        snapshot = json.loads(data)
        if (not isinstance(snapshot, dict) or snapshot.get("schema") != 1
                or not isinstance(snapshot.get("events"), list) or len(snapshot["events"]) > MAX_EVENTS):
            raise ValueError("Invalid agenda schema")
    except FileNotFoundError:
        return "Connect a calendar to see upcoming events here.", []
    except (OSError, ValueError):
        return "Calendar data is temporarily unavailable.", []

    if "connections" in snapshot and not snapshot["connections"]:
        return "Connect a calendar to see upcoming events here.", []
    events = {}
    for event in snapshot["events"]:
        try:
            source, identifier, title, start, end = (event[key] for key in ("source", "id", "title", "start", "end"))
            if not all(isinstance(value, str) and value.strip() for value in (source, identifier, title, start, end)):
                continue
            if len(start) == len(end) == 10:
                day, end_day = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
                if end_day <= day or end_day <= today:
                    continue
                key = max(today, day), False, dt.time.min
                when = "All day"
            else:
                begins, ends = dt.datetime.fromisoformat(start), dt.datetime.fromisoformat(end)
                if begins.utcoffset() is None or ends.utcoffset() is None or ends <= begins or ends <= now:
                    continue
                local_start = begins.astimezone(zone)
                key = max(today, local_start.date()), True, local_start.time()
                when = local_start.strftime("%H:%M") if local_start >= now else "In progress"
            if key[0] < until:
                subject = " ".join(title.split())[:160]
                events[(source, identifier)] = key, when, subject
        except (TypeError, KeyError, ValueError, OverflowError):
            continue
    rows = sorted(events.values())
    if not rows:
        return "No events in the next seven days.", []
    return "Upcoming events", [
        (day.strftime("%a, %b %d"), time, title) for (day, _, _), time, title in rows[:7]
    ]
