"""Local first-run state and FrameOS launcher for a fresh Orange Pi image."""
import argparse
from contextlib import contextmanager, ExitStack
import base64
import datetime as dt
import json
import math
import os
from pathlib import Path
import pwd
import runpy
import subprocess
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo, available_timezones

SETUP_SCENE = "51505150-5150-4515-8515-534554555030"
WIFI_SCENE = "51505150-5150-4515-8515-534554555031"
SLIDESHOW = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
ROOT = Path("/var/lib/steveos-first-run")
PENDING = ROOT / "pending"
DRAFT = ROOT / "draft.json"
SETTINGS = ROOT / "device.json"
LOCALTIME = Path("/etc/localtime")
FRAME_TIME_ZONE = Path("/etc/caribou/frame-time-zone")
POINTER_SPEED = Path("/var/lib/steveos-pointer/speed")
CALENDAR = Path("/usr/local/libexec/caribou-calendar.py")
CALENDAR_SYNC = Path("/etc/systemd/system/caribou-calendar-sync.timer")
CALENDAR_SCENE = "51505150-5150-4515-8515-43414c454e44"
POINTER_GAINS = (1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5)
DEFAULT_POINTER_GAIN = 2
SSMP = Path("/var/lib/steveos-ssmp")
WEATHER = Path("/var/lib/steveos-weather/weather_settings.json")
FRAME = Path("/opt/steveos/frameos-smoke/frame.json")
KEYS = ("1234567890", "QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM-.")
STEPS = ("name", "wifi", "timezone", "weather", "review")
ZONES = ("America/Chicago", "America/New_York", "America/Denver", "America/Los_Angeles",
         "America/Anchorage", "Pacific/Honolulu", "UTC")
KEYBOARD_MOVES = {"ArrowDown": 1, "ArrowRight": 1, "ArrowUp": -1, "ArrowLeft": -1}
KEYBOARD_KEYS = set(KEYBOARD_MOVES) | {"Tab", "Backspace", "Escape", "Enter", "Clear"}


def read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def write(path, value, owner=None, *, mode=0o600):
    fd, name = tempfile.mkstemp(dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            if owner:
                os.fchown(out.fileno(), owner.pw_uid, owner.pw_gid)
            if mode != 0o600:
                os.chmod(temporary, mode)
            json.dump(value, out, ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def initial():
    return {"step": "name", "name": "Steve", "timezone": "America/Chicago",
            "zonePage": 0, "uppercase": False, "city": "", "locations": [], "location": None, "message": ""}


def view(state, zones):
    step = state["step"]
    labels = {"name": "Name this frame", "wifi": "Connect to a network",
              "timezone": "Choose a time zone", "weather": "Add local weather",
              "review": "Review your setup"}
    buttons = []
    def button(x, y, w, h, label, action):
        buttons.append((x, y, w, h, label, action))
    if step != "name":
        button(32, 696, 174, 70, "Back", "back")
    if step == "review":
        button(918, 696, 330, 70, "Start Slideshow", "next")
    else:
        button(1032, 696, 216, 70, "Next", "next")
    if step in ("name", "weather"):
        for row, keys in enumerate(KEYS):
            for col, key in enumerate(keys if state.get("uppercase") else keys.lower()):
                button(32 + col * 112, 270 + row * 88, 102, 76, key, key)
        button(250, 696, 174, 70, "Clear", "clear")
        button(444, 696, 174, 70, "Space", " ")
        button(638, 696, 174, 70, "Delete", "delete")
        button(32, 623, 174, 57, "ABC" if not state.get("uppercase") else "abc", "shift")
    if step == "wifi":
        button(32, 264, 370, 82, "Choose Wi-Fi", "wifi")
    if step == "timezone":
        page = state["zonePage"]
        for index, zone in enumerate(zones[page * 6:page * 6 + 6]):
            button(32 + (index % 2) * 620, 235 + (index // 2) * 96, 594, 78,
                   zone + ("  ✓" if zone == state["timezone"] else ""), zone)
        if page:
            button(250, 696, 208, 70, "Previous zones", "previous")
        if (page + 1) * 6 < len(zones):
            button(484, 696, 208, 70, "More zones", "more")
    if step == "weather":
        if state["locations"]:
            buttons = [item for item in buttons if item[1] == 696]
            for index, loc in enumerate(state["locations"][:4]):
                button(32, 248 + 84 * index, 1216, 72, loc["label"][:70], f"location-{index}")
        button(830, 696, 184, 70, "Search", "search")
    return labels[step], buttons


def keyboard_choice(state, rows, keyboard, default, *, escape="back"):
    """Move focus across available controls or return the focused action."""
    key = keyboard.get("key")
    if key == "Escape":
        return escape
    actions = [row[-1] for row in rows]
    if not actions:
        return None
    current = state.get("focusAction")
    if current not in actions:
        current = None
    if key == "Enter":
        return current if current is not None else default
    if key == "Tab" or key in KEYBOARD_MOVES:
        direction = KEYBOARD_MOVES.get(key, -1 if keyboard.get("shift") else 1)
        index = ((actions.index(current) + direction) % len(actions) if current is not None
                 else len(actions) - 1 if key == "Tab" and direction < 0
                 else actions.index(default) if default in actions else 0)
        state["focusAction"] = actions[index]
    return None


def keyboard_focus(state, rows):
    focused = state.get("focusAction")
    return next((row[:2] for row in rows if row[-1] == focused), None)


def setup_keyboard(state, zones, keyboard):
    step = state["step"]
    key = keyboard.get("key")
    if step in {"name", "weather"} and ("text" in keyboard or key in {"Backspace", "Clear"}):
        if key:
            transition(state, "delete" if key == "Backspace" else "clear", zones, weather_search)
        else:
            field = "name" if step == "name" else "city"
            state[field] = (state[field] + keyboard["text"])[:40]
            state["message"] = ""
            if step == "weather":
                state.update(locations=[], location=None)
        state.pop("focusAction", None)
        return None
    rows = [row for row in view(state, zones)[1] if len(row[-1]) != 1 and row[-1] not in {"shift", "delete"}]
    rows.sort(key=lambda row: (row[1], row[0]))
    default = {"wifi": "wifi", "timezone": state["timezone"]}.get(step, "next")
    if step == "weather" and state["location"] is None:
        if state["locations"]:
            default = "location-0"
        elif state["city"].strip():
            default = "search"
    if default not in [row[-1] for row in rows]:
        default = rows[0][-1]
    selection = keyboard_choice(state, rows, keyboard, default)
    if selection in {"previous", "more", "search"}:
        state.pop("focusAction", None)
    elif (step == "timezone" and selection in zones) or (step == "weather" and (selection or "").startswith("location-")):
        state["focusAction"] = "next"
    return selection


def country_for_zone(zone):
    try:
        for line in Path("/usr/share/zoneinfo/zone.tab").read_text().splitlines():
            if line.startswith("#"):
                continue
            country, _, name, *_ = line.split("\t")
            if name == zone:
                return country
    except (OSError, ValueError):
        pass
    return "US"


def weather_search(query, zone):
    script = (
        "import json,sys;"
        "sys.path[:0]=['/srv/frameos/steve5150/app','/srv/frameos/steve5150/app/arm64-runtime'];"
        "from steve5150.weather import search_locations;"
        "query,country=json.load(sys.stdin);print(json.dumps(search_locations(query, country=country)))"
    )
    result = subprocess.run(
        ["/usr/bin/setpriv", "--reuid=admin", "--regid=admin", "--clear-groups",
         "/usr/bin/python3", "-I", "-B", "-c", script],
        input=json.dumps([query, country_for_zone(zone)]), capture_output=True, text=True, check=True, timeout=12
    )
    return json.loads(result.stdout)[:4]


def transition(state, action, zones, search):
    step = state["step"]
    state["message"] = ""
    if action == "back":
        state["step"] = STEPS[max(0, STEPS.index(step) - 1)]
    elif action == "next":
        if step == "name" and not state["name"].strip():
            state["message"] = "Enter a name for this frame."
        elif step == "review":
            return True
        else:
            state["step"] = STEPS[STEPS.index(step) + 1]
    elif step == "timezone":
        if action in zones:
            state["timezone"] = action
        elif action in ("previous", "more"):
            state["zonePage"] += 1 if action == "more" else -1
    elif step == "weather" and action == "search":
        state.update(locations=[], location=None)
        try:
            if len(state["city"].strip()) >= 2:
                state["locations"] = search(state["city"].strip(), state["timezone"])
            state["message"] = "Choose your city below." if state["locations"] else "Enter a city or tap Next to skip."
        except (OSError, ValueError, subprocess.SubprocessError):
            state["message"] = "Search is unavailable. Try again or tap Next to skip."
    elif step == "weather" and action.startswith("location-"):
        state["location"] = state["locations"][int(action.rsplit("-", 1)[1])]
        state["message"] = "Weather location selected."
    elif step in ("name", "weather"):
        field = "name" if step == "name" else "city"
        if action == "shift":
            state["uppercase"] = not state.get("uppercase", False)
            return False
        if action == "clear":
            state[field] = ""
        elif action == "delete":
            state[field] = state[field][:-1]
        elif len(action) == 1 and len(state[field]) < 40:
            state[field] += action
        if step == "weather":
            state.update(locations=[], location=None)
    return False


def save_timezone(zone):
    if not isinstance(zone, str) or len(zone) > 100 or zone not in available_timezones():
        raise ValueError("Choose a valid time zone.")
    schedule = SSMP / "display_schedule.json"
    previous_schedule = read(schedule, None)
    if previous_schedule is not None and not isinstance(previous_schedule, dict):
        raise ValueError("Display schedule is invalid.")
    try:
        previous_zone = LOCALTIME.resolve(strict=True).relative_to("/usr/share/zoneinfo").as_posix()
    except (OSError, ValueError):
        previous_zone = previous_schedule.get("timezone") if previous_schedule else None
    command = ["/usr/bin/timedatectl", "set-timezone"]
    subprocess.run([*command, zone], check=True, timeout=8)
    if schedule.parent.is_dir():
        try:
            canonical_zone = LOCALTIME.resolve(strict=True).relative_to("/usr/share/zoneinfo").as_posix()
        except (OSError, ValueError):
            canonical_zone = zone
        try:
            write(schedule, {**(previous_schedule or {}), "timezone": canonical_zone}, pwd.getpwnam("admin"))
        except OSError:
            if previous_zone in available_timezones() and previous_zone != zone:
                subprocess.run([*command, previous_zone], check=True, timeout=8)
            raise


def save_weather(location):
    if WEATHER.parent.is_dir():
        write(WEATHER, {**read(WEATHER, {}), "enabled": location is not None,
                        "location": location}, pwd.getpwnam("admin"))


def commit(state):
    save_timezone(state["timezone"])
    save_weather(state["location"])
    write(SETTINGS, {"name": state["name"].strip(), "timezone": state["timezone"]})
    PENDING.unlink()
    DRAFT.unlink(missing_ok=True)
    directory = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def request(action, coordinates=None, *, keyboard=None):
    if not PENDING.is_file():
        return {"complete": True, **({"_scene": SLIDESHOW} if action in {"setup-tap", "setup-key"} else {})}
    state = read(DRAFT, initial())
    zones = [*ZONES, *sorted(available_timezones() - set(ZONES))] if state["step"] == "timezone" else []
    if action in {"setup-tap", "setup-key"}:
        step = state["step"]
        if keyboard is not None:
            state.pop("keyFlash", None)
            selection = setup_keyboard(state, zones, keyboard)
        else:
            x, y = coordinates
            pressed = next((item for item in view(state, zones)[1]
                            if item[0] <= x < item[0] + item[2] and item[1] <= y < item[1] + item[3]), None)
            selection = pressed[-1] if pressed else None
            if pressed:
                state.pop("focusAction", None)
            if pressed and step in ("name", "weather") and (
                    len(selection) == 1 or selection in {"shift", "clear", "delete"}):
                state["keyFlash"] = [*pressed[:2], time.time()]
        if selection == "wifi":
            return {"_scene": WIFI_SCENE}
        elif selection is not None and transition(state, selection, zones, weather_search):
            commit(state)
            return {"complete": True, "_scene": SLIDESHOW}
        if step != state["step"]:
            state.pop("focusAction", None)
            if state["step"] == "timezone":
                zones = [*ZONES, *sorted(available_timezones() - set(ZONES))]
        write(DRAFT, state)
    title, buttons = view(state, zones)
    flash = state.pop("keyFlash", None)
    if not flash or not 0 <= time.time() - flash[2] < 0.8:
        flash = None
    selected_city = state.get("location")
    highlighted = [
        [*item[:5], bool(state["step"] == "timezone" and item[-1] == state["timezone"] or
                        state["step"] == "weather" and selected_city and item[-1].startswith("location-")
                        and state["locations"][int(item[-1].split("-")[-1])] == selected_city)]
        for item in buttons
    ]
    local = dt.datetime.now(ZoneInfo(state["timezone"])).strftime("%H:%M")
    return {**state, "title": title, "number": STEPS.index(state["step"]) + 1,
            "time": local, "clockSynced": Path("/run/systemd/timesync/synchronized").is_file(),
            "buttons": highlighted, "keyFlash": flash[:2] if flash else None,
            "keyboardFocus": keyboard_focus(state, buttons), "complete": False}


SETTINGS_SCENE = "51505150-5150-4515-8515-534554555032"
MENU_SCENE = "4607bd7e-9825-5284-be7d-5e51f4815345"
PAIRING_SCENE = "51505150-5150-4515-8515-504149523031"
POWER_SCENE = "51505150-5150-4515-8515-504f57455230"
SETTINGS_WIFI = "51505150-5150-4515-8515-534554555033"
SETTINGS_DRAFT = Path("/run/steveos-wifi-picker/settings.json")
FACTORY_RESET_ENABLED = Path("/usr/lib/steve-factory/enabled")
BUILD_VERSION = Path("/etc/steveos/build-version")
SPLASH_CONTROLS = Path("/usr/local/libexec/caribou-touch-splash.py")
SPLASH_STORAGE = Path("/usr/local/libexec/caribou-startup-settings.py")
SPLASH_PREVIEWS = Path("/usr/share/caribou/touch-previews")
CONTROL_MENUS = {
    "slideshow": Path("/usr/local/libexec/caribou-display-menu.py"),
    "schedule": Path("/usr/local/libexec/caribou-display-menu.py"),
    "weather-clock": Path("/usr/local/libexec/caribou-weather-menu.py"),
    "photos": Path("/usr/local/libexec/caribou-photos-menu.py"),
    "status": Path("/usr/local/libexec/caribou-support-menu.py"),
    "support": Path("/usr/local/libexec/caribou-support-menu.py"),
    "system": Path("/usr/local/libexec/caribou-support-menu.py"),
    "remote": Path("/usr/local/libexec/caribou-remote-menu.py"),
    "owner-backup": Path("/usr/local/libexec/caribou-backup-menu.py"),
    "owner-restore": Path("/usr/local/libexec/caribou-backup-menu.py"),
}
REMOTE_JOB = Path("/usr/local/libexec/caribou-remote-job.py")
BACKUP_SERVICE = Path("/etc/systemd/system/steve-backup.service")
RESTORE_SERVICE = Path("/etc/systemd/system/caribou-restore-backup.service")
CSMP_CONTROLS = (
    ("photos", "Photos"), ("slideshow", "Slideshow"), ("schedule", "Display Schedule"),
    ("weather-clock", "Weather & Clock"), ("startup", "Startup Screen"), ("status", "Status"),
    ("support", "Support Diagnostics"), ("system", "System Services"), ("remote", "Remote Photo Access"),
    ("pair-phone", "Pair Device"), ("power", "Power"), ("calendar", "Calendar"),
)
PANEL_IMAGE_FIELDS = {"photos": "photoPreview", "remote": "remoteQr"}
COUNTRY_NAMES = Path("/usr/share/zoneinfo/iso3166.tab")
FRAME_SETTINGS_PATHS = {"/api/slideshow", "/api/slideshow/preferences", "/api/display-schedule", "/api/time-zone",
                        "/api/display-control", "/api/weather", "/api/weather/refresh", "/api/weather/locations",
                        "/api/status", "/api/support", "/api/system-control", "/internal/touch/wifi-strength",
                        "/api/remote-access", "/api/remote-access/invite", "/api/photos/delete",
                        "/internal/touch/photos", "/internal/touch/photo-preview",
                        "/internal/touch/support-export", "/internal/touch/calendar", "/internal/touch/access-mode"}
CALENDAR_STEPS = {"calendar", "calendar-guide", "calendar-connect"}
CALENDAR_SHORTCUT = "https://caribou.local:5150/?open=calendar"
TERMINAL_UNIT = Path("/etc/systemd/system/caribou-terminal.service")
ACCESS_SCENE = "51505150-5150-4515-8515-414343455353"
UPDATES_SCENE = "51505150-5150-4515-8515-555044415445"
UPDATES_CLIENT = Path("/usr/local/libexec/caribou-updates/client.py")
UPDATES_STEPS = {"updates", "update-time"}
UPDATE_INSTALLING = Path("/run/caribou-updates/installing")
UPDATE_BUSY = "An update is in progress. Please try again when it finishes."
ACCESS_PATH = "/internal/touch/access-mode"
ACCESS_ENABLED = Path("/etc/caribou/home-access-mode")
CALENDAR_PROVIDERS = (("google", "Google Calendar"), ("outlook", "Outlook"))
CALENDAR_LINK_LIMIT = 2048
CALENDAR_SYMBOLS = ("!@#$%^&*()", "-_+=[]{}:/", r"""\|;'",.<>?""", "~`")
RESET_COUNTDOWN = 10


def current_settings():
    data = initial()
    try:
        zone = LOCALTIME.resolve(strict=True).relative_to("/usr/share/zoneinfo").as_posix()
        ZoneInfo(zone)
    except (OSError, ValueError, KeyError):
        zone = read(SSMP / "display_schedule.json", {}).get("timezone")
        if not isinstance(zone, str) or zone not in available_timezones():
            zone = data["timezone"]
    data["timezone"] = zone
    weather = read(WEATHER, {})
    if weather.get("enabled") and isinstance(weather.get("location"), dict):
        data["location"] = weather["location"]
    return {**data, "step":"settings", "keepPhotos":True}


def country_buttons(state):
    countries = dict(line.split("\t", 1) for line in COUNTRY_NAMES.read_text(encoding="utf-8").splitlines()
                     if line and not line.startswith("#") and "\t" in line)
    query = state["countryQuery"].casefold().strip()
    if query:
        matches = [code for code, name in countries.items() if query == code.casefold() or query in name.casefold()]
        matches.sort(key=lambda code: (code.casefold() != query, countries[code].casefold()))
    else:
        matches = list(dict.fromkeys((state["weatherCountry"], "US", "CA", "GB", "AU")))
    buttons = [(32 + 620 * (i % 2), 274 + 65 * (i // 2), 596, 54,
                f"{countries[code][:37]} ({code})", "country-" + code)
               for i, code in enumerate(code for code in matches[:4] if code in countries)]
    buttons.extend((32 + col * 112, 419 + row * 78, 102, 65, key, key)
                   for row, keys in enumerate(KEYS[1:]) for col, key in enumerate(keys) if key.isalpha())
    buttons.extend(((32, 696, 200, 64, "Cancel", "back"), (250, 696, 185, 64, "Clear", "clear"),
                    (453, 696, 210, 64, "Backspace", "delete"), (681, 696, 185, 64, "Space", " ")))
    return buttons


def pointer_speed():
    try:
        value = read(POINTER_SPEED, DEFAULT_POINTER_GAIN)
    except (OSError, ValueError):
        return DEFAULT_POINTER_GAIN
    return next((gain for gain in POINTER_GAINS if type(value) in (int, float) and gain == value),
                DEFAULT_POINTER_GAIN)


def calendar_shortcut():
    """Only the public CSMP destination belongs in this QR. No feed URL or access token."""
    vendor = "/srv/frameos/steve5150/app/steve5150/vendor/qrcodegen.py"
    if not Path(vendor).is_file():
        return None
    # Use the same encoder as CSMP under its unprivileged account.
    script = """import json, runpy, sys
Q = runpy.run_path(sys.argv[1])["QrCode"]
qr = Q.encode_text(sys.argv[2], Q.Ecc.MEDIUM)
n = qr.get_size()
print(json.dumps([[int(qr.get_module(x,y)) for x in range(n)] for y in range(n)]))
"""
    try:
        result = subprocess.run(
            ["/usr/bin/setpriv", "--reuid=admin", "--regid=admin", "--clear-groups",
             "/usr/bin/python3", "-I", "-B", "-c", script, vendor, CALENDAR_SHORTCUT],
            check=True, capture_output=True, timeout=3)
        matrix = json.loads(result.stdout)
        if isinstance(matrix, list) and 21 <= len(matrix) <= 33 and all(
                isinstance(row, list) and len(row) == len(matrix) and
                all(bit in (0, 1) for bit in row) for row in matrix):
            return matrix
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return None


def calendar_buttons(state):
    if state["step"] == "calendar-guide":
        return [(32, 685, 360, 72, "Back to Calendar", "calendar-cancel"),
                (882, 685, 366, 72, "Type on Frame", "calendar-type")]
    if state["step"] == "calendar":
        return [(32, 685, 350, 72, "Connect Calendar", "calendar-connect")] if CALENDAR_SYNC.is_file() else []
    symbols = state.get("calendarSymbols")
    uppercase = state.get("calendarUppercase")
    rows = CALENDAR_SYMBOLS if symbols else tuple(row if uppercase else row.lower() for row in KEYS)
    return [
        *((32 + index * 380, 249, 356, 64, label, "calendar-provider-" + provider)
          for index, (provider, label) in enumerate(CALENDAR_PROVIDERS)),
        *((32 + col * 112, 375 + row * 64, 102, 54, character, character)
          for row, keys in enumerate(rows) for col, character in enumerate(keys)),
        (32, 685, 270, 72, "Back to Calendar", "calendar-cancel"),
        (318, 685, 155, 72, "Letters" if symbols else "Symbols", "calendar-symbols"),
        (489, 685, 125, 72, "abc" if uppercase else "ABC", "calendar-shift"),
        (630, 685, 140, 72, "Clear", "clear"),
        (786, 685, 194, 72, "Backspace", "delete"),
        (996, 685, 252, 72, "Save Calendar", "calendar-save"),
    ]


def calendar_action(state, option):
    if option == "calendar-connect":
        state.pop("focusAction", None)
        state.update(step="calendar-guide", calendarMatrix=calendar_shortcut(), message="")
    elif option == "calendar-type":
        state.pop("calendarMatrix", None)
        state.pop("focusAction", None)
        state.update(step="calendar-connect", calendarProvider="google", calendarLink="", message="")
    elif option in {"calendar-cancel", "calendar-save"}:
        if option == "calendar-save":
            link = state["calendarLink"]
            if not link:
                state["message"] = "Enter the iCalendar link before saving."
                return
            try:
                frame_settings_api("/internal/touch/calendar", {"provider": state["calendarProvider"], "url": link}, timeout=4)
            except HTTPError as error:
                state["message"] = ("Check that the HTTPS iCalendar link is for the selected provider."
                                    if error.code == 400 else "Could not save the calendar. Try again shortly.")
                return
            except (OSError, ValueError):
                state["message"] = "Could not save the calendar. Try again shortly."
                return
        for key in ("calendarMatrix", "calendarLink", "calendarProvider", "calendarUppercase", "calendarSymbols", "focusAction", "keyFlash"):
            state.pop(key, None)
        state.update(step="calendar", message="Calendar link saved. The agenda updates after the next sync."
                     if option == "calendar-save" else "")
    elif option.startswith("calendar-provider-"):
        state.update(calendarProvider=option.removeprefix("calendar-provider-"), message="")
    elif option == "calendar-symbols":
        state["calendarSymbols"] = not state.get("calendarSymbols")
    elif option == "calendar-shift":
        state.update(calendarUppercase=not state.get("calendarUppercase"), calendarSymbols=False)
    elif option == "delete":
        state.update(calendarLink=state["calendarLink"][:-1], message="")
    elif option == "clear":
        state.update(calendarLink="", message="")
    elif len(option) == 1:
        calendar_type(state, option)


def calendar_type(state, value):
    characters = "".join(character for character in value if "!" <= character <= "~")
    state.update(calendarLink=(state["calendarLink"] + characters)[:CALENDAR_LINK_LIMIT], message="")


def calendar_keyboard(state, keyboard):
    key = keyboard.get("key")
    if state["step"] == "calendar-connect":
        if "text" in keyboard:
            calendar_type(state, keyboard["text"])
            return
        if key in {"Backspace", "Clear"}:
            calendar_action(state, "delete" if key == "Backspace" else "clear")
            return
    if state["step"] == "calendar" and key == "Escape":
        SETTINGS_DRAFT.unlink(missing_ok=True)
        return {"_scene": SLIDESHOW}
    default = {"calendar-connect": "calendar-save", "calendar-guide": "calendar-type"}.get(state["step"], "calendar-connect")
    controls = [row for row in calendar_buttons(state) if row[-1].startswith("calendar-")]
    option = keyboard_choice(state, controls, keyboard, default, escape="calendar-cancel")
    if option:
        calendar_action(state, option)


def access_buttons(state):
    uppercase = state.get("calendarUppercase")
    rows = KEYS if uppercase else tuple(row.lower() for row in KEYS)
    if state.get("calendarSymbols"):
        rows = CALENDAR_SYMBOLS
    return [
        (32, 234, 365, 62, "Passkey required", "access-paired"),
        (414, 234, 365, 62, "Open on Home Network", "access-home"),
        (982, 305, 266, 60, "Hide Password" if state.get("accessVisible") else "Show Password", "access-show"),
        *((32 + col * 112, 375 + row * 64, 102, 54, key, key)
          for row, keys in enumerate(rows) for col, key in enumerate(keys)),
        (32, 685, 290, 72, "Confirm Password" if not state["accessConfigured"] and "accessConfirm" not in state else "Save Access Mode", "access-save"),
        (344, 685, 164, 72, "Letters" if state.get("calendarSymbols") else "Symbols", "calendar-symbols"),
        (530, 685, 135, 72, "abc" if uppercase else "ABC", "calendar-shift"),
        (687, 685, 135, 72, "Clear", "clear"),
        (844, 685, 213, 72, "Backspace", "delete"),
        (1079, 685, 169, 72, "Space", " "),
    ]


def access_action(state, option, *, text=None):
    if text is not None:
        state["accessPassword"] = (state["accessPassword"] + text)[:128]
    elif option == "delete":
        state["accessPassword"] = state["accessPassword"][:-1]
    elif option == "clear":
        state.update(accessPassword="", accessVisible=False)
    elif option == "access-show":
        state["accessVisible"] = not state.get("accessVisible", False)
    elif option == "calendar-symbols":
        state["calendarSymbols"] = not state.get("calendarSymbols")
    elif option == "calendar-shift":
        state.update(calendarUppercase=not state.get("calendarUppercase"), calendarSymbols=False)
    elif option in {"access-paired", "access-home"}:
        state["accessHome"] = option == "access-home"
    elif option == "access-save":
        password = state["accessPassword"]
        confirmation = state.pop("accessConfirm", None)
        state.update(accessPassword="", accessVisible=False)
        if len(password) < 8:
            state["message"] = "Use at least eight characters."
            return
        if not state["accessConfigured"] and confirmation is None:
            state.update(accessConfirm=password, message="Enter the same password again, then save.")
            return
        if confirmation is not None and password != confirmation:
            state["message"] = "Passwords did not match. Enter them again."
            return
        payload = {"password": password, "home": state["accessHome"]}
        if confirmation is not None:
            payload["confirm"] = confirmation
        try:
            result = frame_settings_api(ACCESS_PATH, payload, timeout=5)
        except HTTPError as error:
            state["message"] = ("Too many attempts. Try again in 30 seconds." if error.code == 429
                                else "Check the access password and try again.")
        except (OSError, ValueError):
            state["message"] = "Access settings are unavailable. Try again shortly."
        else:
            state.update(accessConfigured=result["configured"], message="Access mode saved.")
    elif option and len(option) == 1:
        access_action(state, None, text=option)


MATTER_UNIT = Path("/etc/systemd/system/caribou-matter.service")
MATTER_SOCKET = "/run/caribou-matter/control.sock"


def matter_request(action):
    """Only the local frame can request a first-time setup code."""
    import socket
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(4)
            client.connect(MATTER_SOCKET)
            client.sendall((action + "\n").encode("ascii"))
            with client.makefile("rb") as response:
                result = json.loads(response.readline(8192))
        if isinstance(result, dict) and result.get("state") in (
                "waiting", "ready", "paired", "pairing", "paused"):
            return result
    except (OSError, ValueError, TypeError):
        pass
    return {"state": "waiting"}


MATTER_TARGETS = {"screen": "Screen", "weather": "Weather", "calendar": "Calendar",
                  "cowbell": "Cowbell", "extras": "Action Hub"}


def matter_name_rows(state):
    if state["step"] == "matter-names":
        return [*((32, 251 + j*76, 342, 62, title, key)
                  for j, (key, title) in enumerate(MATTER_TARGETS.items())),
                (32, 685, 366, 72, "Back to Smart Home", "back")]
    upper, symbols = state.get("matterUpper"), state.get("matterSymbols")
    rows = CALENDAR_SYMBOLS if symbols else KEYS if upper else tuple(row.lower() for row in KEYS)
    return [
        *((32 + col * 122, 363 + row * 65, 112, 55, key, key)
          for row, keys in enumerate(rows) for col, key in enumerate(keys)),
        (32, 685, 150, 72, "Cancel", "back"),
        (194, 685, 158, 72, "Letters" if symbols else "Symbols", "symbols"),
        (364, 685, 120, 72, "abc" if upper else "ABC", "shift"),
        (496, 685, 128, 72, "Clear", "clear"),
        (636, 685, 199, 72, "Backspace", "delete"),
        (847, 685, 145, 72, "Space", " "),
        (1004, 685, 244, 72, "Save Name", "save"),
    ]


def matter_names_page(state, coordinates=None, keyboard=None):
    editing = state["step"] == "matter-edit"
    rows = matter_name_rows(state)
    option = text = None
    if coordinates is not None:
        x, y = coordinates
        option = next((key for a, b, w, h, _, key in rows if a <= x < a+w and b <= y < b+h), None)
    elif keyboard:
        if editing and "text" in keyboard:
            text = keyboard["text"]
        elif editing and keyboard.get("key") in {"Backspace", "Clear"}:
            option = "delete" if keyboard["key"] == "Backspace" else "clear"
        else:
            controls = [row for row in rows if not editing or row[-1] in {"back", "save"}]
            option = keyboard_choice(state, controls, keyboard, "save" if editing else "screen")
    if option or text is not None:
        state.pop("focusAction", None)
        state["message"] = ""
    if not editing and option == "back":
        state.pop("matterLabels", None)
        state.update(step="smart-home")
        write(SETTINGS_DRAFT, state)
        return smart_home(state)
    if not editing and option in MATTER_TARGETS:
        state.update(step="matter-edit", matterTarget=option, matterName=state["matterLabels"][option])
    elif editing:
        if option == "save":
            key = state["matterTarget"]
            import unicodedata
            name = unicodedata.normalize("NFC", " ".join(state["matterName"].split()))
            if not name:
                state["message"] = "Enter a name before saving."
            else:
                result = matter_request("rename:" + json.dumps({"key": key, "name": name}))
                labels = result.get("labels") or {}
                if result.get("nameError"):
                    state["message"] = result["nameError"]
                elif labels.get(key) != name:
                    state["message"] = "Could not confirm the change. Check the name and try again."
                else:
                    state.update(matterLabels=labels, message="Name saved. Check the device name in your smart home app.")
                    option = "back"
        if option == "back":
            for field in ("matterUpper", "matterSymbols", "matterName", "matterTarget"):
                state.pop(field, None)
            state.update(step="matter-names")
        elif option == "shift":
            state.update(matterUpper=not state.get("matterUpper"), matterSymbols=False)
        elif option == "symbols":
            state["matterSymbols"] = not state.get("matterSymbols")
        elif option == "clear":
            state["matterName"] = ""
        elif option == "delete":
            state["matterName"] = state["matterName"][:-1]
        elif text is not None or (option and len(option) == 1):
            value = state["matterName"] + (text if text is not None else option)
            if not value.isprintable():
                state["message"] = "Use printable characters only."
            elif len(value.encode("utf-8")) > 32:
                state["message"] = "Matter names can use up to 32 bytes. Try a shorter name."
            else:
                state["matterName"] = value
    if coordinates is not None or keyboard:
        write(SETTINGS_DRAFT, state)
    rows = matter_name_rows(state)
    page = dict(step=state["step"], stayOpen=True, keyboardFocus=keyboard_focus(state, rows),
                message=state.get("message", ""),
                buttons=[[*box, label, action == "save", False] for *box, label, action in rows])
    if state["step"] == "matter-edit":
        page.update(title="Smart Home  ·  " + MATTER_TARGETS[state["matterTarget"]],
                    description="Choose a short, distinct name you can say out loud.",
                    matterName=state["matterName"], nameBytes=len(state["matterName"].encode("utf-8")))
    else:
        page.update(title="Smart Home  ·  Device Names",
                    description="Tap a control to rename it. Google Home and Alexa may keep their own names.",
                    lines=[[408, 291 + j*76, state["matterLabels"][key], 836]
                           for j, key in enumerate(MATTER_TARGETS)])
    return page


def smart_home(state, coordinates=None):
    # Resolve taps against the controls last drawn. Keep the invitation out of the draft.
    previous = state.get("matterState")
    actions = {"ready": "pair", "paused": "resume", "paired": "pause", "pairing": "cancel"}
    action = "view" if previous == "pairing" else "status"
    if coordinates is not None:
        x, y = coordinates
        if previous in {"ready", "paired", "paused"} and 904 <= x < 1220 and 268 <= y < 333:
            response = matter_request("names")
            labels = response.get("labels")
            if (not response.get("nameError") and isinstance(labels, dict)
                    and all(isinstance(labels.get(key), str) for key in MATTER_TARGETS)):
                state.update(step="matter-names", matterLabels=labels, message="")
                state.pop("focusAction", None)
                write(SETTINGS_DRAFT, state)
                return matter_names_page(state)
            action = "names-unavailable"
        if 685 <= y < 757:
            if 32 <= x < 398:
                if previous == "pairing":
                    matter_request("cancel")
                return None
            if previous == "paired" and not state.get("extraPaired") and 457 <= x < 823:
                action = "extras"
            if 882 <= x < 1248:
                action = actions.get(previous, "status")
        if previous == "paired" and 560 <= y < 632:
            for j, name in enumerate(("weather", "calendar", "cowbell")):
                if 60 + j*392 <= x < 428 + j*392:
                    action = ("deny:" if name in state.get("matterActions", []) else "allow:") + name
    unavailable = action == "names-unavailable"
    result = matter_request("status" if unavailable else action)
    extra_paired = bool(result.get("extraPaired"))
    if extra_paired != state.get("extraPaired", False):
        state["extraPaired"] = extra_paired
        write(SETTINGS_DRAFT, state)
    allowed = result.get("actions", [])
    if allowed != state.get("matterActions", []):
        state["matterActions"] = allowed
        write(SETTINGS_DRAFT, state)
    mode = result["state"]
    if previous != mode:
        state["matterState"] = mode
        write(SETTINGS_DRAFT, state)
    names = [name for name in result.get("controllers", []) if name in
             ("Google Home", "Amazon Alexa", "Apple Home", "Other Matter controller")]
    labels = {"paired": "Pause Matter", "paused": "Resume Matter", "ready": "Pair Smart Home",
              "pairing": "Cancel Pairing", "waiting": "Refresh"}
    buttons = [[32, 685, 366, 72, "Back to Settings", False, False],
               [882, 685, 366, 72, labels[mode], mode == "ready", False]]
    details = {
        "ready": ("Connect a smart home", "Choose Pair Smart Home, then scan the code in your smart home app.",
                  "Screen power works first. Choose optional voice controls after pairing."),
        "paired": ("Connected controllers", "Add another assistant from your existing smart home app.",
                   "In Google Home, open the device settings and choose Linked Matter apps & services.",
                   "Optional voice actions show information on the frame. Calendar can reveal private events."),
        "paused": ("Control paused", "Your pairings are saved. Resume Matter to use voice control again.",
                   "The display schedule and touch controls still work."),
        "pairing": ("Add this frame", "Scan the code in Google Home or Alexa.", "Keep this screen open while pairing."),
        "waiting": ("Waiting for the frame", "Checking the display and Matter service. This page refreshes automatically."),
    }
    if result.get("extras"):
        details["pairing"] = ("Add action hub", "Scan this code in Alexa to add the three controls.",
                              "Keep this screen open while pairing.")
    if mode == "paired":
        if not result.get("extraPaired"):
            buttons.append([457,685,366,72,"Pair Actions",False,False])
        details["paired"] = ("Connected controllers",
            "Share screen power through your existing smart home app.",
            "Action hub connected." if result.get("extraPaired") else "Missing controls in Alexa? Choose Pair Actions to connect the hub.",
            "Calendar can reveal private events. Enable only the controls you need.")
        for j, name in enumerate(("Weather", "Calendar", "Cowbell")):
            active = name.lower() in allowed
            buttons.append([60+j*392,560,368,72,name + (" · On" if active else " · Off"),active,False])
    if mode in {"ready", "paired", "paused"}:
        buttons.append([904, 268, 316, 65, "Device Names", False, False])
    heading, *notes = details[mode]
    if unavailable:
        notes[0] = "Device names are unavailable. Try again shortly."
    lines = [[60, 412 + 54*j, note, 720 if mode == "pairing" else 1152] for j, note in enumerate(notes)]
    page = dict(step="smart-home", title="Smart Home", description="Matter  ·  Screen power",
                matterState=mode, matterHeading=heading, controllers=names, buttons=buttons,
                lines=lines, stayOpen=True, countdownRefresh=2 if mode in {"waiting", "pairing"} else 8)
    invite = result.get("invite")
    if mode == "pairing" and invite:
        seconds = int(invite["seconds"])
        page["matterMatrix"] = invite["matrix"]
        lines.extend([[60, 535, "Setup code   " + invite["code"], 720],
                      [60, 586, f"Expires in {seconds//60}:{seconds%60:02d}", 720]])
    return page


AUDIO_CONTROL = Path("/usr/local/libexec/caribou-cowbell.py")
VOLUME_TRACK = (208, 335, 864, 110)


def volume_buttons(info):
    ready = info is not None
    muted = ready and info["muted"]
    level = info["volume"] if ready else 0
    playable = ready and info["available"] and not muted and level > 0 and BELL_PLAYER.is_file()
    # Keep a generous touch target on either side of the tappable level bar.
    return [
        (68, 335, 110, 110, "-", "lower", level == 0),
        (1102, 335, 110, 110, "+", "raise", not ready or level == 100),
        (68, 492, 560, 84, "Unmute" if muted else "Mute", "mute", not ready),
        (652, 492, 560, 84, "Test Sound", "test", not playable),
        (32, 685, 316, 72, "Back to Settings", "back", False),
    ]


def volume_info(value):
    if (not isinstance(value, dict) or type(value.get("volume")) is not int
            or not 0 <= value["volume"] <= 100 or not isinstance(value.get("muted"), bool)
            or not isinstance(value.get("output"), str) or not isinstance(value.get("available"), bool)):
        raise ValueError("Invalid audio status")
    return {key: value[key] for key in ("volume", "muted", "available", "output")}


def volume_page(state, coordinates=None, keyboard=None):
    """Only explicit user actions may write a level or play the short test sound."""
    try:
        audio = runpy.run_path(str(AUDIO_CONTROL))
        info = volume_info(audio["audio_status"]())
    except (OSError, ValueError, KeyError, ImportError, RuntimeError, subprocess.SubprocessError):
        info = None

    rows = volume_buttons(info)
    active = [row[:-1] for row in rows if not row[-1]]
    option = level = None
    if coordinates is not None:
        state.pop("focusAction", None)
        x, y = coordinates
        left, top, width, height = VOLUME_TRACK
        if info and left <= x < left + width and top <= y < top + height:
            level = round(100 * (x - left) / (width - 1))
        else:
            option = next((key for l, t, w, h, _, key in active if l <= x < l + w and t <= y < t + h), None)
    elif keyboard:
        key = keyboard.get("key")
        if key in KEYBOARD_MOVES or keyboard.get("text") == "m":
            option = ("mute" if not key else "raise" if key in {"ArrowUp", "ArrowRight"} else "lower")
            state.pop("focusAction", None)
        else:
            option = keyboard_choice(state, active, keyboard, None)
    if option == "back":
        return None

    notice = state.get("notice", "") if time.monotonic() < state.get("noticeUntil", 0) else ""
    if coordinates is not None or keyboard:
        notice = ""
    if info:
        if option in {"raise", "lower"}:
            level = min(100, max(0, info["volume"] + (5 if option == "raise" else -5)))
        try:
            if level is not None and level != info["volume"]:
                # Raising the saved level never overrides an explicit mute.
                info = volume_info(audio["set_audio"](volume=level))
            elif option == "mute":
                info = volume_info(audio["set_audio"](muted=not info["muted"]))
            elif option == "test":
                subprocess.run(["/usr/bin/systemctl", "start", "caribou-cowbell@ring.service"],
                               timeout=2, check=True, capture_output=True)
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
            notice = ("Could not start the test sound." if option == "test"
                      else "Could not confirm the new volume. Check the level and try again.")

    rows = volume_buttons(info)
    active = [row[:-1] for row in rows if not row[-1]]
    if not keyboard_focus(state, active):
        state.pop("focusAction", None)
    if coordinates is not None or keyboard:
        if notice:
            state.update(notice=notice, noticeUntil=time.monotonic() + 5)
        else:
            state.pop("notice", None)
            state.pop("noticeUntil", None)
        write(SETTINGS_DRAFT, state)
    return {"step": "volume", "audio": info, "track": VOLUME_TRACK,
            "message": notice, "keyboardFocus": keyboard_focus(state, active),
            "buttons": [[*rect, label, key == "mute" and bool(info and info["muted"]), disabled]
                        for *rect, label, key, disabled in rows]}


def open_volume():
    state = {"step": "volume"}
    write(SETTINGS_DRAFT, state)
    return volume_page(state)


def organized_home(step):
    """Modern frames have a separate, dedicated CSMP tile on the main menu."""
    if step not in {"settings", "csmp"} or not ACCESS_ENABLED.is_file():
        return None

    def row(y, *items):
        width = (1216 - 20 * (len(items) - 1)) // len(items)
        return [(32 + i * (width + 20), y, width, 76, label, key)
                for i, (key, label) in enumerate(items)]

    if step == "settings":
        device = [("wifi", "Wi-Fi"), ("timezone", "Time Zone")]
        if POINTER_SPEED.parent.is_dir():
            device.append(("pointer", "Pointer Speed"))
        if MATTER_UNIT.is_file():
            device.append(("smart-home", "Smart Home"))
        if AUDIO_CONTROL.is_file():
            device.append(("volume", "Volume"))
        utilities = [("support", "Support Diagnostics"), ("system", "System Services")]
        if TERMINAL_UNIT.is_file():
            utilities.append(("terminal", "Terminal"))
        if UPDATES_CLIENT.is_file():
            utilities.insert(0, ("updates", "Security & Updates"))
        else:
            utilities.append(("about", "About"))
        return [
            *row(262, *device),
            *row(360, *utilities),
            *([(1000, 690, 248, 72, "About", "about")] if utilities[0][0] == "updates" else []),
            *row(535, ("reset-keep", "System Reset"), ("reset-delete", "Full System Reset")),
        ]
    controls = [
        *row(256, ("photos", "Photos"), ("slideshow", "Slideshow"), ("schedule", "Display Schedule")),
        *row(350, ("weather-clock", "Weather & Clock"), ("calendar", "Calendar"), ("startup", "Startup Screen")),
        *row(509, ("remote", "Remote Photo Access"), ("access-mode", "Access Mode")),
    ]
    if CONTROL_MENUS.get("owner-backup") and CONTROL_MENUS["owner-backup"].is_file() and BACKUP_SERVICE.is_file():
        backup = [("owner-backup", "Back Up Now")]
        if RESTORE_SERVICE.is_file():
            backup.append(("owner-restore", "Restore Backup"))
        controls.extend(row(604, *backup))
    return controls


# Reading layout for the 1280 x 800 frame. Each run has an x position, baseline,
# text and optional emphasis. Pixie needs separate text nodes for mixed styles.
ABOUT_STORY = (
    (48, 219, "I don’t fucking know. Do you have any idea how hard it is to name something when every good name"),
    (48, 251, "is already taken, sometimes by people making the same thing you are, but their version is way better?"),
    (48, 301, "I wanted to call it FrameOS. Then I Googled \"FrameOS\" and discovered the FrameOS folks went"),
    (48, 333, "and made an amazing project so close to what I had in mind that I decided to"),
    (48, 365, "steal—"),
    (126, 365, "cough", "italic"),
    (193, 365, "—"),
    (219, 365, "err, uhhh, umm", "bold"),
    (384, 365, "—build on their work and give them credit right up front."),
    (48, 415, "So now I call this fork Caribou. It shows pictures, connects to your calendar, and displays the local"),
    (48, 447, "weather. Someday it’ll talk to Home Assistant. I’m"),
    (590, 447, "trying", "italic"),
    (661, 447, "to document the hell out of it from day one,"),
    (48, 479, "partly so you can build your own and partly so I can remember what the fuck I did, how I did it,"),
    (48, 511, "and why I did it that way. Spoiler alert. Codex fixed whatever I couldn’t get to work."),
    (48, 564, "It was supposed to be"),
    (290, 564, "just", "bold"),
    (338, 564, "a picture frame."),
    (48, 607, "When I told my wife my idea, I said, “I’ll have it done in a month, promise.”"),
    (48, 651, "Then I got high one night and decided to add more cowbell.", "final"),
)


# Only releases inside the artwork count. The menu worker holds picker_lock,
# and the private Settings draft already has the lifetime of this About visit.
BELL_PLAYER = Path("/etc/systemd/system/caribou-cowbell@.service")
BELL_PLAYING = Path("/run/caribou-cowbell-quote")


def tap_cowbell(state, now):
    if BELL_PLAYING.is_dir():
        state.pop("_bellTaps", None)
        return None
    taps = [stamp for stamp in state.get("_bellTaps", ()) if 0 <= now - stamp <= 4.0]
    taps.append(now)
    state["_bellTaps"] = taps
    if len(taps) >= 5:
        state.pop("_bellTaps")
        cue = "quote"
    elif not state.get("_bellHinted"):
        state["_bellHinted"] = True
        cue = "ring"
    else:
        return None
    if BELL_PLAYER.is_file():
        # Type=exec returns after the player starts. It owns its entire playback.
        try:
            subprocess.run(["/usr/bin/systemctl", "start", f"caribou-cowbell@{cue}.service"],
                           timeout=1, check=True, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            pass  # A silent display can still animate the bell.
    return cue


def settings_buttons(state, zones):
    step = state["step"]
    organized = organized_home(step)
    if organized is not None:
        return organized
    if step == "settings":
        buttons = [
            (32, 270, 380, 100, "Wi-Fi", "wifi"),
            (450, 270, 380, 100, "Time Zone", "timezone"),
            (868, 270, 380, 100, "Weather & Clock", "weather-clock") if CONTROL_MENUS["weather-clock"].is_file()
            else (868, 270, 380, 100, "Weather", "weather"),
            (32, 410, 380, 80, "System Reset", "reset-keep"),
            (450, 410, 380, 80, "Full System Reset", "reset-delete"),
            (868, 410, 380, 80, "About", "about"),
        ]
        if SPLASH_CONTROLS.is_file() and SPLASH_STORAGE.is_file():
            buttons.append((32, 553, 380, 80, "Startup Screen", "startup"))
        if CONTROL_MENUS["slideshow"].is_file():
            buttons.extend(((450, 553, 380, 80, "Slideshow", "slideshow"),
                            (868, 553, 380, 80, "Display Schedule", "schedule")))
        if POINTER_SPEED.parent.is_dir():
            buttons.append((32, 650, 380, 70, "Pointer Speed", "pointer"))
        elif all(key in CONTROL_MENUS and CONTROL_MENUS[key].is_file()
                 for key in ("photos", "support", "system", "remote")):
            buttons.append((32, 650, 380, 70, "More Controls", "more"))
        if AUDIO_CONTROL.is_file():
            buttons.append((450, 650, 380, 70, "Volume", "volume"))
        return buttons
    if step == "about":
        return [(32, 685, 366, 72, "Back to Settings", "back")]
    if step == "terminal":
        return [(32, 685, 366, 72, "Back to Settings", "back"),
                (882, 685, 366, 72, "Open Terminal", "terminal-open")]
    if step == "pointer":
        return [
            *((32 + 310 * (index % 4), 278 + 110 * (index // 4), 286, 86, f"{speed}×", f"pointer-{speed}")
              for index, speed in enumerate(POINTER_GAINS)),
            (32, 675, 300, 64, "Back to Settings", "back"),
        ]
    if step == "more":
        keys = ("photos", "support", "system", "remote")
        labels = dict(CSMP_CONTROLS)
        return [(32 + 418 * (i % 2), 270 + 118 * (i // 2), 394, 85, labels[key], key)
                for i, key in enumerate(keys)] + [(32, 675, 300, 64, "Back to Settings", "back")]
    if step == "csmp":
        controls = CSMP_CONTROLS
        if ACCESS_ENABLED.is_file():
            controls += (("access-mode", "Access Mode"),)
        backup_menu = CONTROL_MENUS.get("owner-backup")
        if backup_menu is not None and backup_menu.is_file() and BACKUP_SERVICE.is_file():
            controls += (("owner-backup", "Back Up Now"),)
            if RESTORE_SERVICE.is_file():
                controls += (("owner-restore", "Restore Backup"),)
        return [(32 + 414 * (i % 3), 260 + 102 * (i // 3), 388, 80, label, section)
                for i, (section, label) in enumerate(controls)
                if section != "calendar" or CALENDAR.is_file()]
    if step in CALENDAR_STEPS:
        return calendar_buttons(state)
    if step == "access-mode":
        return access_buttons(state)
    if step == "weather-country":
        return country_buttons(state)
    if step == "reset":
        return [
            (128, 584, 174, 70, "Cancel", "back"),
            (813, 584, 342, 70, "Restart Now" if state.get("resetQueued") else "I Understand", "confirm-reset"),
        ]
    buttons = [(*item[:4], "Save" if item[-1] == "next" else item[4], item[-1])
               for item in view(state, zones)[1]]
    if step == "weather":
        offset = 4 * state.get("locationPage", 0)
        data = {**state, "locations": state["locations"][offset:offset + 4]}
        buttons = [(*item[:4], "Save Location" if item[-1] == "next" else item[4], item[-1])
                   for item in view(data, zones)[1]] if state.get("weatherParent") else buttons
        buttons = [(x, y + 36, w, h, label, f"location-{offset + int(action.rsplit('-', 1)[1])}")
                   if action.startswith("location-") else (x, y, w, h, label, action)
                   for x, y, w, h, label, action in buttons]
        buttons.append((944, 148, 304, 60, "Turn Weather Off", "weather-off"))
        if state.get("weatherParent"):
            buttons.append((670, 148, 252, 60, "Country: " + state["weatherCountry"], "weather-country"))
            if offset:
                buttons.append((32, 622, 300, 54, "Previous Results", "location-page-back"))
            if offset + 4 < len(state["locations"]):
                buttons.append((350, 622, 300, 54, "More Results", "location-page-next"))
    return buttons


def factory_reset_available():
    try:
        return FACTORY_RESET_ENABLED.read_bytes() == b"factory-reset-test-v1\n"
    except OSError:
        return False


@contextmanager
def update_interlock():
    """Prevent a new install from starting between a power/reset check and dispatch."""
    with ExitStack() as stack:
        if UPDATES_CLIENT.is_file():
            try:
                stack.enter_context(runpy.run_path(str(UPDATES_CLIENT))["transaction"]())
            except (KeyError, ImportError, ValueError, OSError):
                yield False
                return
        yield not UPDATE_INSTALLING.exists()


def start_factory_reset(state):
    with update_interlock() as allowed:
        if allowed:
            prepare_reset(state)
        else:
            state["message"] = UPDATE_BUSY


def prepare_reset(state):
    if not state.get("resetQueued"):
        photos = "keep" if state["keepPhotos"] else "delete"
        try:
            subprocess.run(
                ["/usr/bin/systemctl", "start", f"factory-reset-request@{photos}.service"],
                check=True, timeout=14, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError):
            state["message"] = "Could not prepare the reset. Check recovery status and try again."
            return
        state["resetQueued"] = True
    try:
        subprocess.run(
            ["/usr/bin/systemctl", "--no-block", "reboot"],
            check=True, timeout=3, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        state["message"] = "Reset prepared. Tap Restart Now to continue."
    else:
        state["resetRebooting"] = True
        state["message"] = "Restarting to reset Steve."


def startup_preview(name):
    if not name or Path(name).name != name:
        return None
    try:
        with (SPLASH_PREVIEWS / (name + ".jpg")).open("rb") as preview:
            data = preview.read(96 * 1024 + 1)
    except OSError:
        return None
    if len(data) <= 96 * 1024 and data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
        return base64.b64encode(data).decode("ascii")
    return None


def startup_response(state, coordinates=None):
    storage = runpy.run_path(str(SPLASH_STORAGE))
    controls = runpy.run_path(str(SPLASH_CONTROLS))
    catalog = storage["artwork_catalog"](SPLASH_PREVIEWS.parent)
    if not catalog or not catalog["general"]:
        raise ValueError("Startup artwork unavailable")
    path = SSMP / "startup_splash.json"
    opening = state["step"] != "startup"
    if opening:
        saved = storage["preferences"](path, catalog)
        state.update(step="startup", splash=controls["initial"](saved, catalog), splashBaseline=saved)
    draft = state["splash"]
    if coordinates is not None:
        x, y = coordinates
        buttons = controls["view"](draft, catalog)["buttons"]
        action = next((key for l, t, w, h, _, key, _, disabled in buttons
                       if not disabled and l <= x < l + w and t <= y < t + h), None)
        if action == "splash-back":
            return None
        if action and controls["tap"](draft, catalog, action):
            try:
                current = storage["preferences"](path, catalog)
                if current == state["splashBaseline"]:
                    owner = pwd.getpwnam("admin")
                    saved = draft["preferences"]
                    storage["save"](path, saved, catalog, owner=(owner.pw_uid, owner.pw_gid))
                    state["splashBaseline"] = saved
                    draft["message"] = "Saved for the next startup."
                else:
                    draft = controls["initial"](current, catalog)
                    draft["message"] = "Settings changed in CSMP. Review the latest choices."
                    state.update(splash=draft, splashBaseline=current)
            except (OSError, ValueError):
                draft["message"] = "Could not save startup settings. Try again."
    if opening or coordinates is not None:
        write(SETTINGS_DRAFT, state)
    page = controls["view"](draft, catalog)
    page["buttons"] = [[*rect, "Back to CSMP" if state.get("fromCsmp") and key == "splash-back" else label,
                        selected, disabled]
                       for *rect, label, key, selected, disabled in page["buttons"]]
    return {**page, "step": "startup", "title": "Startup Screen",
            "stayOpen": draft["preferences"] != state["splashBaseline"],
            "description": "Preview artwork and choose what Caribou shows during startup.",
            "previewBase64": startup_preview(page["previewName"])}


def frame_settings_api(path, payload=None, *, parameters=None, timeout=15):
    if path not in FRAME_SETTINGS_PATHS:
        raise ValueError("Unexpected local settings route")
    key = read(FRAME, {})["frameAccessKey"]
    url = "http://127.0.0.1:5151" + path
    if parameters:
        url += "?" + urlencode(parameters)
    request = Request(url, None if payload is None else json.dumps(payload).encode("utf-8"),
                      {"X-Caribou-Frame-Key": key, "Content-Type": "application/json"})
    with urlopen(request, timeout=timeout) as reply:
        result = json.loads(reply.read(65537))
    if not isinstance(result, dict):
        raise ValueError("Unexpected local settings response")
    return result


def controls_response(state, coordinates=None, *, opening=None):
    section = opening or state["step"]
    menu = runpy.run_path(str(CONTROL_MENUS[section]))
    job = runpy.run_path(str(REMOTE_JOB)) if section == "remote" and REMOTE_JOB.is_file() else None
    if opening:
        blank = {"step": "remote", "owner": False, "status": {}}
        if job and job["poll_remote_job"](blank):
            state.update(step=section, control=blank)
        else:
            state.update(step=section, control=menu["initial"](section, frame_settings_api))
    draft = state["control"]
    job_changed = bool(job and not opening and job["poll_remote_job"](draft))
    if section == "owner-backup" and not opening:
        job_changed = menu["poll"](draft, frame_settings_api)
    if section == "status" and not opening and coordinates is None and draft.get("tab") == "Network":
        # Recover the current reading on a cold render without rewriting the draft.
        menu["poll"](draft, frame_settings_api)
    if coordinates is not None:
        x, y = coordinates
        action = next((key for l, t, w, h, _, key, _, disabled in menu["view"](draft)["buttons"]
                       if not disabled and l <= x < l + w and t <= y < t + h), None)
        if action == "back-settings" and state.get("directStatus"):
            action = None
        if action == "back-settings":
            return None
        if action == "open-photo-pairing" and section == "photos":
            return {"_scene": PAIRING_SCENE}
        if action == "weather-location":
            selected = frame_settings_api("/api/weather").get("selectedLocation") or {}
            state.update(step="weather", weatherParent=True, locations=[], location=None, locationPage=0,
                         city="", weatherCountry=selected.get("country") or country_for_zone(state["timezone"]))
            write(SETTINGS_DRAFT, state)
            return settings_request("settings-status")
        if section == "owner-restore" and action == "apply":
            with update_interlock() as allowed:
                if allowed:
                    menu["tap"](draft, action, frame_settings_api)
                else:
                    draft["message"] = UPDATE_BUSY
        elif job and action == "yes":
            job["start_remote_job"](draft)
        elif action:
            menu["tap"](draft, action, frame_settings_api)
    if opening or coordinates is not None or job_changed:
        write(SETTINGS_DRAFT, state)
    page = menu["view"](draft)
    page["buttons"] = [[*rect, "Back to CSMP" if state.get("fromCsmp") and key == "back-settings" else label,
                        selected, disabled]
                       for *rect, label, key, selected, disabled in page["buttons"]
                       if not (state.get("directStatus") and key == "back-settings")]
    media = PANEL_IMAGE_FIELDS.get(section)
    if media:
        page["hasPanelImage"] = bool(page.pop(media, None))
    # Pairing, network sign-in and backup jobs can take longer than the idle
    # interval. Never throw away a partially entered schedule or unsaved edit.
    hold = (section in {"weather-clock", "remote", "owner-backup", "owner-restore"}
            or bool(draft.get("editing")) or draft.get("options") != draft.get("baseline"))
    return {**page, "step": section, "controlMenu": True, "stayOpen": hold}


def save_weather_location(state, off):
    menu = runpy.run_path(str(CONTROL_MENUS["weather-clock"]))
    payload = {"enabled": False} if off else {"enabled": True, "locationId": state["location"]["id"],
                                               "locationQuery": state["city"].strip()}
    try:
        current = frame_settings_api("/api/weather", payload)
    except (OSError, ValueError, KeyError):
        state["message"] = "Could not save the location. Try again when connected."
        return
    draft = state["control"]
    menu["refresh_state"](draft, current, menu["changes"](draft))
    draft["message"] = "Weather overlay turned off." if off else "Weather location saved."
    state.update(step="weather-clock", message="")


def settings_home(from_csmp=False):
    state = current_settings()
    if from_csmp:
        state.update(step="csmp", fromCsmp=True)
    return state


def update_status():
    """Read only the local updater snapshot. A view must never trigger a network check."""
    try:
        info = runpy.run_path(str(UPDATES_CLIENT))["status"]()
        if isinstance(info, dict) and isinstance(info.get("state"), str):
            return info
    except (OSError, KeyError, TypeError, ValueError, ImportError):
        pass
    return {"state": "unavailable", "message": "The update service is unavailable. Try again shortly."}


def update_rows(editing):
    if not editing:
        return [
            (32, 685, 284, 72, "Back to Settings", "back"),
            (336, 685, 256, 72, "Check Now", "check"),
            (612, 685, 356, 72, "Choose Date & Time", "pick"),
            (988, 685, 260, 72, "Update Now", "now"),
        ]
    rows = []
    for x, width, field in ((32, 536, "day"), (588, 320, "hour"), (928, 320, "minute")):
        rows.extend([(x, 350, 80, 86, "-", field + "-down"),
                     (x + width - 80, 350, 80, 86, "+", field + "-up")])
    return [*rows, (32, 501, 392, 70, "In 30 Minutes", "half-hour"),
            (444, 501, 392, 70, "In 1 Hour", "hour"), (856, 501, 392, 70, "Tomorrow", "tomorrow"),
            (32, 685, 284, 72, "Cancel", "back"), (882, 685, 366, 72, "Schedule Update", "schedule")]


def update_page(state, coordinates=None, keyboard=None):
    """A separate local scene keeps tap and keyboard routes out of setup and reset screens."""
    info = update_status()
    editing = state["step"] == "update-time"
    now = dt.datetime.now(ZoneInfo(state["timezone"])).replace(tzinfo=None, second=0, microsecond=0)
    selected = dt.datetime.fromisoformat(state["when"]) if editing else now + dt.timedelta(minutes=30)
    rows = update_rows(editing)
    disabled = update_disabled(info)
    option = None
    if coordinates is not None:
        x, y = coordinates
        option = next((key for a, b, w, h, _, key in rows if a <= x < a+w and b <= y < b+h), None)
    elif keyboard:
        active = [row for row in rows if row[-1] not in disabled]
        option = keyboard_choice(state, active, keyboard, "back")
    if option:
        state.pop("focusAction", None)
        state.pop("error", None)
        if option == "back":
            if not editing:
                SETTINGS_DRAFT.unlink(missing_ok=True)
                return {"_scene": SETTINGS_SCENE}
            editing = False
        elif option in disabled:
            state["error"] = "Update status changed. Check the latest status before continuing."
        elif option == "pick":
            editing = True
        elif option in {"half-hour", "hour", "tomorrow"}:
            selected = now + dt.timedelta(minutes={"half-hour": 30, "hour": 60, "tomorrow": 1440}[option])
        elif option in {"check", "now", "schedule"}:
            try:
                submit = runpy.run_path(str(UPDATES_CLIENT))["request"]
                if option == "schedule":
                    # A concurrent CSMP edit must never silently reinterpret the chosen time.
                    zone = current_settings()["timezone"]
                    if zone != state["timezone"]:
                        state["timezone"] = zone
                        raise ValueError("Time zone changed. Check your update time and try again.")
                    info = submit("schedule", selected.isoformat(timespec="minutes"))
                else:
                    info = submit(option)
            except ValueError as error:
                state["error"] = str(error)
            except (OSError, ImportError, KeyError, TypeError):
                state["error"] = "Could not confirm the update request. Check the status and try again."
            else:
                editing = False
        elif editing:
            field, direction = option.split("-")
            delta = 1 if direction == "up" else -1
            if field == "day":
                other = selected + dt.timedelta(days=delta)
                if 0 <= (other.date() - now.date()).days <= 30:
                    selected = other
                else:
                    state["error"] = "Choose a date from today through the next 30 days."
            elif field == "hour":
                selected = selected.replace(hour=(selected.hour+delta) % 24)
            elif field == "minute":
                selected = selected.replace(minute=(selected.minute+delta) % 60)
        state["step"] = "update-time" if editing else "updates"
        if editing:
            state["when"] = selected.isoformat(timespec="minutes")
        else:
            state.pop("when", None)
    if option or keyboard:
        write(SETTINGS_DRAFT, state)
    rows = update_rows(editing)
    disabled = update_disabled(info)
    data = {key: info.get(key) for key in ("state", "attention", "message", "lastCheck", "nextRun",
                                          "rebootRequired", "available")}
    return {"step": state["step"], "title": "Schedule Update" if editing else "Security & Updates",
            "description": (f"Choose a time within 30 days. Local time is {now:%H:%M} in {state['timezone']}."
                            if editing else "A display schedule lets Caribou install security updates while the screen sleeps."),
            "update": data, "date": selected.strftime("%a, %b %d, %Y"),
            "hour": selected.strftime("%H"), "minute": selected.strftime("%M"),
            "message": state.get("error", ""), "stayOpen": True,
            "buttons": [[*box, label, key in {"now", "schedule"}, key in disabled] for *box, label, key in rows],
            "keyboardFocus": keyboard_focus(state, rows),
            "countdownRefresh": 3 if info["state"] in {"checking", "installing", "queued"} else 30}


def update_disabled(info):
    if info["state"] in {"checking", "installing", "queued", "unavailable"}:
        return {"check", "pick", "now", "schedule"}
    if info["state"] != "scheduled" and not info.get("available"):
        return {"pick", "now", "schedule"}
    return set()


def settings_request(action, coordinates=None, *, keyboard=None):
    if PENDING.is_file():
        return {"_scene": SETUP_SCENE}
    if action == "settings-open-updates":
        state = {"step": "updates", "timezone": current_settings()["timezone"]}
        write(SETTINGS_DRAFT, state)
        return update_page(state)
    if action == "settings-open-calendar":
        if not CALENDAR.is_file():
            return {"_scene": MENU_SCENE}
        state = current_settings()
        state.update(step="calendar", message="")
        write(SETTINGS_DRAFT, state)
    if action == "settings-access-view":
        # Only the renderer requests this, outside the cached scene state.
        entry = read(SETTINGS_DRAFT, {})
        if (entry.get("step") == "access-mode" and entry.get("accessVisible") is True
                and ACCESS_ENABLED.is_file()):
            return {"entry": entry.get("accessPassword", "")}
        return {}
    if action == "settings-open-access":
        SETTINGS_DRAFT.unlink(missing_ok=True)
        if not ACCESS_ENABLED.is_file():
            return {"_scene": MENU_SCENE}
        try:
            mode = frame_settings_api(ACCESS_PATH, timeout=3)
        except (OSError, ValueError):
            return {"_scene": MENU_SCENE}
        state = current_settings()
        state.update(step="access-mode", accessConfigured=mode["configured"], accessHome=mode["home"],
                     accessPassword="", accessVisible=False, message="")
        write(SETTINGS_DRAFT, state)
    if action in {"settings-open", "settings-open-csmp"}:
        write(SETTINGS_DRAFT, settings_home(action == "settings-open-csmp"))
    if action == "settings-open-status":
        state = current_settings()
        state["directStatus"] = True
        if CONTROL_MENUS["status"].is_file():
            return controls_response(state, opening="status")
        return {"_scene": MENU_SCENE}
    state = read(SETTINGS_DRAFT, None) or current_settings()
    if action in {"settings-updates-key", "settings-updates-tap", "settings-updates-status"}:
        if state["step"] not in UPDATES_STEPS:
            return {}
        if coordinates and 1000 <= coordinates[0] < 1248 and 25 <= coordinates[1] < 89:
            SETTINGS_DRAFT.unlink(missing_ok=True)
            return {"_scene": SLIDESHOW}
        return update_page(state, coordinates, keyboard)
    if state["step"] in UPDATES_STEPS:
        return {}
    if action == "settings-volume-key":
        if state["step"] == "settings" and keyboard.get("text") == "v" and AUDIO_CONTROL.is_file():
            return open_volume()
        if state["step"] != "volume":
            return {}
    if action == "settings-matter-key" and state["step"] not in {"matter-names", "matter-edit"}:
        return {}
    if action == "settings-calendar-key":
        if state["step"] not in CALENDAR_STEPS:
            return {}
        result = calendar_keyboard(state, keyboard)
        if result is not None:
            return result
        write(SETTINGS_DRAFT, state)
    if action == "settings-access-key":
        if state["step"] != "access-mode":
            return {}
        key = keyboard.get("key")
        if key == "Escape":
            SETTINGS_DRAFT.unlink(missing_ok=True)
            return {"_scene": MENU_SCENE}
        if "text" in keyboard:
            access_action(state, None, text=keyboard["text"])
        elif key in {"Clear", "Backspace"}:
            access_action(state, "clear" if key == "Clear" else "delete")
        else:
            controls = [row for row in access_buttons(state) if row[-1].startswith("access-")]
            access_action(state, keyboard_choice(state, controls, keyboard, "access-save"))
        write(SETTINGS_DRAFT, state)
    if action == "settings-media":
        section = state["step"]
        field = PANEL_IMAGE_FIELDS.get(section)
        if field and "control" in state:
            menu = runpy.run_path(str(CONTROL_MENUS[section]))
            return {"data": menu["view"](state["control"]).get(field)}
        return {"data": None}
    if coordinates is not None and state["step"] != "reset":
        x, y = coordinates
        if 1000 <= x < 1248 and 25 <= y < 89:
            if state.get("matterState") == "pairing":
                matter_request("cancel")
            SETTINGS_DRAFT.unlink(missing_ok=True)
            return {"_scene": SLIDESHOW if state["step"] in CALENDAR_STEPS else MENU_SCENE}
    if state["step"] == "volume":
        page = volume_page(state, coordinates, keyboard)
        if page is not None:
            return page
        state, action = settings_home(), "settings-status"
        write(SETTINGS_DRAFT, state)
    if state["step"] in {"matter-names", "matter-edit"}:
        return matter_names_page(state, coordinates, keyboard)
    if state["step"] == "smart-home":
        page = smart_home(state, coordinates)
        if page is not None:
            return page
        state, action = settings_home(), "settings-status"
        write(SETTINGS_DRAFT, state)
    if state["step"] == "startup":
        page = startup_response(state, coordinates)
        if page is not None:
            return page
        state, action = settings_home(state.get("fromCsmp")), "settings-status"
        write(SETTINGS_DRAFT, state)
    if state["step"] in CONTROL_MENUS:
        page = controls_response(state, coordinates)
        if page is not None:
            return page
        from_more = state.get("fromMore")
        state, action = settings_home(state.get("fromCsmp")), "settings-status"
        if from_more:
            state["step"] = "more"
        write(SETTINGS_DRAFT, state)
    zones = [] if state["step"] == "access-mode" else [*ZONES, *sorted(available_timezones() - set(ZONES))]
    now = time.monotonic()
    bell_cue = None
    if action == "settings-tap":
        x, y = coordinates
        target = next((item for item in settings_buttons(state, zones)
                       if item[0] <= x < item[0]+item[2] and item[1] <= y < item[1]+item[3]), None)
        option = target[-1] if target else None
        step = state["step"]
        if step == "settings" and option == "updates":
            return {"_scene": UPDATES_SCENE}
        if step == "settings" and option == "volume":
            return open_volume()
        if option == "access-mode":
            return {"_scene": ACCESS_SCENE}
        if step == "access-mode":
            access_action(state, option)
            option = None
        if step in CALENDAR_STEPS and option:
            calendar_action(state, option)
            if len(option) == 1 or option in {"delete", "clear", "calendar-shift", "calendar-symbols"}:
                state["keyFlash"] = [*target[:2], time.time()]
            option = None
        if option in {"pair-phone", "power"}:
            return {"_scene": PAIRING_SCENE if option == "pair-phone" else POWER_SCENE}
        if option == "wifi":
            return {"_scene": SETTINGS_WIFI}
        if option == "startup":
            return startup_response(state)
        if option in CONTROL_MENUS:
            state["fromMore"] = step == "more"
            try:
                return controls_response(state, opening=option)
            except (OSError, ValueError, KeyError):
                state.update(message="Settings panel is starting. Try again shortly.")
        elif step == "weather-country" and option:
            if option == "back" or option.startswith("country-"):
                if option.startswith("country-"):
                    state.update(weatherCountry=option.removeprefix("country-"), locations=[], location=None, locationPage=0)
                state.update(step="weather", message="")
            elif option == "clear":
                state["countryQuery"] = ""
            elif option == "delete":
                state["countryQuery"] = state["countryQuery"][:-1]
            elif len(option) == 1 and len(state["countryQuery"]) < 40:
                state["countryQuery"] += option
        elif option == "weather-country":
            state.update(step="weather-country", countryQuery="", message="")
        elif option in {"location-page-back", "location-page-next"}:
            state["locationPage"] += 1 if option == "location-page-next" else -1
        elif option == "calendar":
            return {"_scene": CALENDAR_SCENE}
        elif step == "about" and 1024 <= x < 1224 and 506 <= y < 670:
            bell_cue = tap_cowbell(state, now)
        elif step == "settings" and option == "smart-home":
            state.update(step=option, message="")
            if not Path(MATTER_SOCKET).exists():
                subprocess.run(["/usr/bin/systemctl", "--no-block", "start", MATTER_UNIT.name],
                               timeout=3, capture_output=True)
            return smart_home(state)
        elif step == "settings" and option in {"about", "terminal"}:
            state.update(step=option, message="")
        elif step == "terminal" and option == "terminal-open":
            if TERMINAL_UNIT.is_file() and not PENDING.exists():
                try:
                    subprocess.run(["/usr/bin/systemctl", "--no-block", "start", TERMINAL_UNIT.name],
                                   check=True, timeout=4, capture_output=True)
                    state.update(message="Opening the local login screen…")
                except (OSError, subprocess.SubprocessError):
                    state.update(message="Could not start Terminal. Please try again.")
        elif option == "pointer":
            state.update(step="pointer", pointerGain=pointer_speed(), message="")
        elif step == "pointer" and option and option.startswith("pointer-"):
            gain = next(speed for speed in POINTER_GAINS if option == f"pointer-{speed}")
            try:
                write(POINTER_SPEED, gain, mode=0o644)
                state.update(pointerGain=gain, message=f"Pointer speed saved at {gain}×.")
            except OSError:
                state["message"] = "Could not save pointer speed. Try again."
        elif step == "settings" and option in {"timezone", "weather", "more"}:
            state.update(step=option,message="")
        elif option in {"reset-keep", "reset-delete"}:
            state.update(step="reset", keepPhotos=option == "reset-keep", resetStarted=now, message="")
        elif option == "back":
            if step == "weather" and state.get("weatherParent"):
                state.update(step="weather-clock", message="")
            elif not state.get("resetQueued"):
                state = settings_home(state.get("fromCsmp"))
        elif option == "confirm-reset":
            if (factory_reset_available() and not state.get("resetRebooting")
                    and now >= state.get("resetStarted", math.inf) + RESET_COUNTDOWN):
                start_factory_reset(state)
        elif option == "next" and step == "timezone":
            if FRAME_TIME_ZONE.is_file():
                try:
                    frame_settings_api("/api/time-zone", {"timeZone": state["timezone"]}, timeout=25)
                except (OSError, ValueError):
                    state["message"] = "Could not save the time zone. Try again."
                else:
                    state = {**current_settings(), "message": "Time zone saved."}
            else:
                save_timezone(state["timezone"])
                state = {**current_settings(), "message": "Time zone saved."}
        elif option == "weather-off" or (option == "next" and state.get("location")):
            if state.get("weatherParent"):
                save_weather_location(state, option == "weather-off")
            else:
                save_weather(None if option == "weather-off" else state["location"])
                state = {**current_settings(), "message":"Weather settings saved."}
        elif option == "next":
            state["message"] = "Choose a city or turn weather off."
        elif option:
            def find_weather(query, zone):
                if not state.get("weatherParent"):
                    return weather_search(query, zone)
                state["locationPage"] = 0
                return frame_settings_api("/api/weather/locations", parameters={
                    "query": query, "country": state["weatherCountry"],
                })["locations"]
            transition(state, option, zones, find_weather)
            if step == "weather" and not state["locations"]:
                state["locationPage"] = 0
            if len(option) == 1 or option in {"shift","clear","delete"}:
                state["keyFlash"] = [*target[:2],time.time()]
        write(SETTINGS_DRAFT,state)
        if state["step"] in CONTROL_MENUS:
            return controls_response(state)
    titles = {
        "settings":("Device settings","Choose a setting to change."),
        "csmp":("Caribou Settings Management Panel","Choose a control to open."),
        "more":("More Controls","Manage photos, support diagnostics, services, and remote uploads."),
        "pointer":("Pointer Speed","Choose a speed, then move the mouse to try it."),
        "calendar":("Calendar",""),
        "calendar-guide":("Connect Calendar", "Use a computer or phone on the same network as the frame."),
        "about":("Caribou?", ""),
        "terminal":("Terminal", "Use a physical keyboard to sign in on this frame."),
        "access-mode":("Access Mode", "Home Network lets anyone on your local network open CSMP. Remote access still requires pairing."),
        "calendar-connect":("Connect Calendar", "Choose your provider and enter its read-only HTTPS iCalendar link."),
        "timezone":("Time Zone","Choose a zone and tap Save."),
        "weather":("Weather","Search for a city, then select it and tap Save."),
        "weather-country":("Weather Country", "Type a country name or a two-letter code."),
        "reset":("System Reset" if state["keepPhotos"] else "Full System Reset",
                 "Reset SteveOS to a fresh setup and keep your photos." if state["keepPhotos"]
                 else "Reset SteveOS to a fresh setup."),
    }
    title, description = titles[state["step"]]
    organized = state["step"] in {"settings", "csmp"} and ACCESS_ENABLED.is_file()
    if organized:
        description = ("Open CSMP for photos, weather, display and backup controls." if state["step"] == "settings"
                       else "Wi-Fi and time zone are in Settings. Pair Device is on the main menu.")
    countdown = 0
    countdown_refresh = None
    message = state["message"]
    available = False
    reset_queued = state.get("resetQueued", False)
    if state["step"] == "reset":
        available = factory_reset_available()
        if UPDATE_INSTALLING.exists():
            available = False
            countdown_refresh = 5
            message = UPDATE_BUSY
        elif available:
            remaining = state.get("resetStarted", now) + RESET_COUNTDOWN - time.monotonic()
            countdown = max(0, math.ceil(remaining))
            if countdown:
                message = f"Please wait {countdown} seconds."
                countdown_refresh = remaining - (countdown - 1) + 0.05
        else:
            message = "System reset is unavailable on this image."
    buttons = []
    rows = settings_buttons(state, zones)
    for *rect,label,key in rows:
        selected = ((state["step"] == "access-mode"
                     and key == ("access-home" if state["accessHome"] else "access-paired"))
                    or key == f"calendar-provider-{state.get('calendarProvider')}"
                    or key == f"pointer-{state.get('pointerGain')}" or key==state["timezone"]
                    or (key.startswith("location-") and key.removeprefix("location-").isdigit() and state.get("location")==
                        state["locations"][int(key.rsplit("-",1)[1])]))
        disabled = (key == "confirm-reset" and (not available or countdown > 0 or state.get("resetRebooting"))
                    or reset_queued and key == "back")
        buttons.append([*rect,label,selected,bool(disabled)])
    flash = state.get("keyFlash")
    version = None
    if state["step"] in {"settings", "about"}:
        try:
            version = BUILD_VERSION.read_text(encoding="utf-8").strip() or None
        except (OSError, UnicodeError):
            pass
    lines = []
    if state["step"] == "weather-country":
        lines.append([32, 259, state["countryQuery"] or "Choose a country or start typing."])
    elif state["step"] == "terminal":
        lines.extend([
            [32, 302, "1.  Open Terminal to pause the slideshow."],
            [32, 371, "2.  Enter the password for admin. Nothing appears while you type."],
            [32, 440, "3.  Type exit and press Enter to return to the slideshow."],
            [32, 555, "If you don’t sign in within 60 seconds, the slideshow resumes."],
        ])
    elif state["step"] == "calendar-guide":
        lines.extend([
            [32, 294, "1.  Scan the code or open this address on your computer.", 798],
            [76, 340, CALENDAR_SHORTCUT, 755],
            [32, 407, "2.  Unlock CSMP if asked. Choose your calendar provider.", 798],
            [32, 474, "3.  Paste your private iCalendar link and save.", 798],
            [32, 553, "Allow up to five minutes for events to sync.", 798],
            [32, 594, "Return to Calendar to see your events.", 798],
        ])
        if not state.get("calendarMatrix"):
            lines[0][2] = "1.  Open this address on your computer or phone."
    elif state["step"] == "calendar":
        agenda = runpy.run_path(str(CALENDAR))
        description, events = agenda["read_agenda"](ZoneInfo(state["timezone"]))
        for index, (day, when, label) in enumerate(events):
            y = 285 + index * 53
            lines.extend(([32, y, day, 184], [232, y, when, 135], [384, y, label, 864]))
    elif state["step"] == "calendar-connect":
        description = ("Use Google Calendar's secret HTTPS iCalendar link." if state["calendarProvider"] == "google"
                       else "Use Outlook's published HTTPS ICS link.")
        length = len(state["calendarLink"])
        lines.append([52, 352, f"Link hidden ({length} characters)" if length else "iCalendar link"])
    elif state["step"] == "access-mode":
        label = ("Repeat Password:" if "accessConfirm" in state else
                 "Access Password:" if state["accessConfigured"] else "Create Password:")
        lines.append([52, 343, label, 226])
    public_state = {key: value for key, value in state.items()
                    if key not in {"calendarLink", "accessPassword", "accessConfirm", "_bellTaps", "_bellHinted"}}
    if state["step"] == "access-mode":
        public_state["accessLength"] = len(state["accessPassword"])
    if state["step"] == "about":
        public_state["story"] = ABOUT_STORY
        if bell_cue:
            public_state["bellCue"] = bell_cue
    return {**public_state,"title":title,
            "organized": organized,
            "stayOpen": (state["step"] in CALENDAR_STEPS | {"about", "access-mode", "weather", "weather-country", "timezone"}
                         or reset_queued),
            "keyboardFocus":keyboard_focus(state, rows) if state["step"] in CALENDAR_STEPS | {"access-mode"} else None,"description":description,"buttons":buttons,"countdown":countdown,"message":message,
            "osVersion":version,"lines":lines,
            "countdownRefresh":countdown_refresh,
            "keyFlash":flash[:2] if flash and 0<=time.time()-flash[2]<0.8 else None,
            "time":dt.datetime.now(ZoneInfo(state["timezone"])).strftime("%H:%M")}


def dispatch(scene, attempts=1):
    data = read(FRAME, {})
    key = data["frameAccessKey"]
    url = "http://127.0.0.1:8787/event/setCurrentScene?k=" + quote(key)
    req = Request(url, json.dumps({"sceneId": scene}).encode(),
                  {"Content-Type": "application/json"}, method="POST")
    for _ in range(attempts):
        try:
            with urlopen(req, timeout=1):
                return
        except OSError:
            time.sleep(0.4)
    raise RuntimeError("Could not open the touchscreen setup wizard")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("launch",))
    parser.parse_args()
    if PENDING.is_file():
        dispatch(SETUP_SCENE, attempts=15)
