#!/usr/bin/python3 -I
"""Orange Pi weather feed and local owner settings."""
import argparse
from dataclasses import asdict, replace
import datetime as dt
import fcntl
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import weather

STATE = Path("/var/lib/steveos-weather")
SETTINGS = STATE / "weather_settings.json"
CACHE = STATE / "weather_cache.json"


def settings():
    return weather.load_settings(SETTINGS) if SETTINGS.exists() else weather.WeatherSettings(enabled=True)


def payload():
    try:
        cache = weather.load_cache(CACHE)
    except (ValueError, OSError):
        cache = None
    return weather.api_payload(settings(), cache)


def refresh(force=False):
    before = settings()
    if not before.enabled:
        return "disabled"
    if not force:
        cache = payload()["weather"] or {}
        try:
            age = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(cache["fetchedAt"])
            if 0 <= age.total_seconds() < 600:
                return "current"
        except (ValueError, TypeError, KeyError):
            pass
    with tempfile.TemporaryDirectory(prefix=".refresh-", dir=STATE) as directory:
        staged = Path(directory) / "cache.json"
        weather.refresh_weather(staged, before)
        with (STATE / "settings.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if settings() != before:
                return "settings-changed"
            staged.replace(CACHE)
    return "refreshed"


def update(changes):
    allowed = (set(asdict(weather.WeatherSettings())) - {"location"}) | {"locationId"}
    if not isinstance(changes, dict) or changes.keys() - allowed:
        raise ValueError("Unknown preference. Use show for the available fields.")
    changes = changes.copy()
    selected = changes.pop("locationId", None)
    location = weather.resolve_location(selected) if selected is not None else None
    with (STATE / "settings.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        before = settings()
        new = weather.parse_settings({**asdict(before), **changes})
        if location is not None:
            new = replace(new, location=location)
        weather.save_settings(SETTINGS, new)
    return asdict(new)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/internal/weather" or self.headers.get("X-Forwarded-For"):
            self.send_error(404)
            return
        try:
            body = json.dumps(payload()).encode()
        except (OSError, ValueError):
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="command", required=True)
    actions.add_parser("serve")
    actions.add_parser("show")
    refresh_parser = actions.add_parser("refresh")
    refresh_parser.add_argument("--force", action="store_true")
    setter = actions.add_parser("set")
    setter.add_argument("json")
    locations = actions.add_parser("locations")
    locations.add_argument("query")
    locations.add_argument("--country", default="US")
    args = parser.parse_args()
    try:
        if args.command == "serve":
            with HTTPServer(("127.0.0.1", 5151), Handler) as server:
                server.serve_forever()
            return
        if args.command == "refresh":
            print(refresh(args.force))
            return
        if args.command == "show":
            result = asdict(settings())
        elif args.command == "set":
            result = update(json.loads(args.json))
        else:
            result = weather.search_locations(args.query, args.country)
        print(json.dumps(result, indent=2))
    except Exception as error:
        if isinstance(error, ValueError):
            print(str(error), file=sys.stderr)
        else:
            print(f"Weather operation unavailable ({type(error).__name__}).", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
