"""Private read-only Google and Outlook subscriptions and iCalendar import."""
from base64 import b64decode, b64encode
from contextlib import contextmanager
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from zoneinfo import ZoneInfo

from .display_control import atomic_json

LIMIT = 2 * 1024 * 1024
PROVIDERS = {
    "google": {"calendar.google.com", "www.google.com"},
    "outlook": {"outlook.live.com", "outlook.office.com", "outlook.office365.com"},
}
SOURCES = {*PROVIDERS, "file"}


def valid_feed(provider, url):
    if provider not in PROVIDERS or not isinstance(url, str) or not 1 <= len(url) <= 2048:
        raise ValueError("Invalid calendar address")
    if any(ord(char) < 33 or char == "\\" for char in url):
        raise ValueError("Invalid calendar address")
    link = urlsplit(url)
    if (link.scheme != "https" or link.hostname not in PROVIDERS[provider]
            or link.username is not None or link.password is not None or link.port not in (None, 443)
            or link.fragment or not link.path.lower().endswith(".ics")):
        raise ValueError("Use a published HTTPS iCalendar address from the selected provider")
    if provider == "google" and not link.path.startswith("/calendar/ical/"):
        raise ValueError("Use a Google Calendar iCalendar address")
    if provider == "outlook" and not link.path.startswith("/owa/calendar/"):
        raise ValueError("Use an Outlook published calendar address")
    return url


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_feed(provider, url):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    request = Request(valid_feed(provider, url), headers={"Accept": "text/calendar"})
    with opener.open(request, timeout=8) as response:
        return response.read(LIMIT + 1)


def occurrences(data, provider, zone, *, now=None):
    from icalendar import Calendar
    import recurring_ical_events

    if len(data) > LIMIT:
        raise ValueError("Calendar file is too large")
    calendar = Calendar.from_ical(data)
    events = calendar.walk("VEVENT")
    if len(events) > 4000:
        raise ValueError("Calendar contains too many events")
    for event in events:
        rule = event.get("RRULE")
        if rule is not None and (not hasattr(rule, "get") or
                any(str(freq) not in {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"} for freq in rule.get("FREQ", []))
                or any(key in rule for key in ("BYSECOND", "BYMINUTE"))):
            raise ValueError("Unsupported calendar recurrence")
    today = (now or dt.datetime.now(dt.timezone.utc)).astimezone(zone).date()
    start = dt.datetime.combine(today, dt.time.min, zone)
    stop = start + dt.timedelta(days=8)
    output = []
    for entry in recurring_ical_events.of(calendar).between(start, stop):
        if str(entry.get("STATUS", "")).upper() == "CANCELLED":
            continue
        begin = entry.decoded("DTSTART")
        end = entry.decoded("DTEND", None)
        if isinstance(begin, dt.datetime):
            begin = begin if begin.tzinfo else begin.replace(tzinfo=zone)
            end = end if isinstance(end, dt.datetime) else begin + dt.timedelta(minutes=1)
            end = end if end.tzinfo else end.replace(tzinfo=zone)
            if end <= begin:
                end = begin + dt.timedelta(minutes=1)
        else:
            if not isinstance(end, dt.date) or end <= begin:
                end = begin + dt.timedelta(days=1)
        title = " ".join(str(entry.get("SUMMARY", "Untitled event")).split())[:160] or "Untitled event"
        output.append({"source": provider, "id": hashlib.sha256(f"{entry.get('UID', '')}:{begin.isoformat()}".encode()).hexdigest(),
                       "title": title, "start": begin.isoformat(), "end": end.isoformat()})
        if len(output) > 250:
            raise ValueError("Too many upcoming events")
    return output


def snapshot(path):
    try:
        with path.open("rb") as file:
            data = file.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            return {}
        value = json.loads(data)
        return value if isinstance(value, dict) and isinstance(value.get("connections"), dict) else {}
    except (OSError, ValueError):
        return {}


@contextmanager
def transaction(path):
    import fcntl
    with path.with_suffix(".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield snapshot(path).get("connections", {})


def publish(path, connections):
    atomic_json(path, {"schema": 1, "connections": connections,
                       "events": [event for entry in connections.values() for event in entry.get("events", [])]})


def public_status(path):
    connections = snapshot(path).get("connections", {})
    return {provider: {"updatedAt": entry.get("updatedAt"), "status": entry.get("status", "waiting")}
            for provider, entry in connections.items()}


def configure(path, provider, *, url=None, events=None, contents=None):
    if provider not in SOURCES:
        raise ValueError("Unknown calendar provider")
    if url is not None:
        url = valid_feed(provider, url)
    with transaction(path) as connections:
        if url is not None:
            connections[provider] = {"url": url, "status": "waiting"}
        elif events is not None:
            connections[provider] = {"events": events, "status": "ready", "updatedAt": now_iso(),
                                     "contents": b64encode(contents).decode("ascii")}
        else:
            connections.pop(provider, None)
        publish(path, connections)


def now_iso():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sync(path, zone):
    for provider, old in snapshot(path).get("connections", {}).items():
        url = old.get("url")
        contents = old.get("contents")
        if not url and not contents:
            continue
        try:
            data = fetch_feed(provider, url) if url else b64decode(contents, validate=True)
            rows = occurrences(data, provider, zone)
            changes = {"events": rows, "updatedAt": now_iso(), "status": "ready"}
        except Exception:
            changes = {"status": "unavailable"}
        with transaction(path) as connections:
            current = connections.get(provider)
            if current is not None and current.get("url") == url and current.get("contents") == contents:
                current.update(changes)
                publish(path, connections)


if __name__ == "__main__":
    db = Path(os.environ["STEVE5150_DB"])
    with Path("/etc/localtime").open("rb") as local:
        sync(db.with_name("calendar.json"), ZoneInfo.from_file(local))
