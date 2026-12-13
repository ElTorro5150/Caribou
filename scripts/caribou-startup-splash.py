"""Select and render one Caribou startup splash per Linux boot."""
import argparse
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
from random import SystemRandom
import struct
import tempfile
import time

ART = Path("/usr/share/caribou")
SETTINGS = Path("/etc/caribou/splash.json")
OWNER_SETTINGS = Path("/var/lib/steveos-ssmp/startup_splash.json")
STATE = Path("/var/lib/caribou-splash/rotation.json")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
CLOCK_SYNC = Path("/run/systemd/timesync/synchronized")
SPLASH_SECONDS = 10
REFRESH_SECONDS = 0.2


def read_object(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def holiday_date(rule, year):
    kind = rule["type"]
    if kind == "year_table":
        day = rule["by_year"].get(str(year))
        return date.fromisoformat(f"{year}-{day}") if day else None
    if kind == "fixed":
        return date.fromisoformat(f"{year}-{rule['month_day']}")
    if kind == "weekday_in_range":
        start = date.fromisoformat(f"{year}-{rule['start']}")
        end = date.fromisoformat(f"{year}-{rule['end']}")
        weekdays = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
        day = start + timedelta(days=(weekdays.index(rule["weekday"]) - start.weekday()) % 7)
        return day if day <= end else None
    raise ValueError("Unknown holiday rule")


def matching_holiday(catalog, preferences, local_date, installed, choose=SystemRandom().choice):
    if not local_date or preferences.get("holidaysEnabled", True) is not True:
        return None
    if "holidayPools" in catalog:
        day = date.fromisoformat(local_date)
        monday = day - timedelta(days=day.weekday())
        sunday = monday + timedelta(days=6)
        candidates = []
        for index, (key, pool) in enumerate(catalog["holidayPools"].items()):
            eligible = [name for name in pool if name in installed]
            if not eligible or key in preferences.get("disabledHolidays", []):
                continue
            rule = catalog["holidayWindows"][key]["calendar"]
            for year in range(monday.year, sunday.year + 1):
                holiday = holiday_date(rule, year)
                if holiday and monday <= holiday <= sunday:
                    candidates.append((abs((holiday - day).days), index, eligible))
        return choose(min(candidates)[-1]) if candidates else None
    parts = local_date.split("-", 1)
    year, day = parts if len(parts[0]) == 4 else ("", local_date)
    candidates = []
    for key, artwork in catalog["holidays"].items():
        if artwork not in installed or key in preferences.get("disabledHolidays", []):
            continue
        rule = catalog.get("holidayWindows", {}).get(key, {"start": key, "end": key, "date": key})
        if "years" in rule:
            rule = rule["years"].get(year)
        if rule and rule["start"] <= day <= rule["end"]:
            candidates.append((day != rule["date"], rule["end"], key, artwork))
    return min(candidates)[-1] if candidates else None


def select(catalog, preferences, state, boot_id, local_date, installed, shuffle):
    default = catalog["default"]
    fallback = next((name for name in (default, catalog.get("backupFallback")) if name in installed), None)
    if state.get("boot") == boot_id:
        return None, state
    general = [
        name for name in catalog["general"]
        if name in installed and name not in preferences.get("disabledGeneral", [])
    ]
    updated = {**state, "boot": boot_id}
    if not state.get("firstShown"):
        return fallback, {**updated, "firstShown": True}

    if preferences.get("enabled") is False:
        return None, updated

    holiday = matching_holiday(catalog, preferences, local_date, installed, shuffle)
    if holiday is not None:
        return holiday, updated

    if preferences.get("mode") == "shuffle" and general:
        seen = state.get("seen", [])
        remaining = [name for name in general if name not in seen]
        if not remaining:
            seen = []
            remaining = [name for name in general if name != state.get("lastGeneral")] or general
        name = shuffle(remaining)
        return name, {**updated, "seen": [*seen, name], "lastGeneral": name}

    fixed = preferences.get("fixed", default)
    if fixed in general or fixed == default and default in installed:
        return fixed, updated
    return fallback or next(iter(general), None), updated


def fit(image, size, background="#070d20"):
    from PIL import Image, ImageOps

    scaled = ImageOps.contain(image.convert("RGBA"), size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", size, background)
    offset = ((size[0] - scaled.width) // 2, (size[1] - scaled.height) // 2)
    canvas.paste(scaled, offset, scaled)
    return canvas


def framebuffer_layout(info, stride):
    width, height, virtual_width, virtual_height, xoffset, yoffset, bpp, grayscale, *colors = struct.unpack_from("20I", info)
    if (not 0 < width <= 3840 or not 0 < height <= 2160 or bpp != 32 or grayscale
            or xoffset or virtual_width < width or stride < virtual_width * 4
            or not 1 <= virtual_height // height <= 4 or virtual_height % height
            or yoffset % height or yoffset + height > virtual_height
            or colors[:9] != [16, 8, 0, 8, 8, 0, 0, 8, 0]
            or colors[9:] not in ([24, 8, 0], [0, 0, 0])):
        raise ValueError("unsupported framebuffer layout")
    return width, height, virtual_height // height


def clock_date():
    if not CLOCK_SYNC.is_file():
        return None
    return datetime.now().date().isoformat()


def save_state(path, state):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        pending = Path(output.name)
        try:
            json.dump(state, output)
            output.flush()
            os.fsync(output.fileno())
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def draw(fb, data, pages):
    for page in range(pages):
        fb.seek(page * len(data))
        view = memoryview(data)
        while view:
            count = fb.write(view)
            if not count:
                raise OSError("short framebuffer write")
            view = view[count:]


def hold(fb, data, pages):
    deadline = time.monotonic() + SPLASH_SECONDS
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(remaining, REFRESH_SECONDS))
        # The console can draw during startup. Refresh the already decoded frame.
        draw(fb, data, pages)


def main(check=False):
    import fcntl
    from PIL import Image

    catalog = read_object(ART / "catalog.json")
    preferences = {**read_object(SETTINGS), **read_object(OWNER_SETTINGS)}
    for key in ("disabledGeneral", "disabledHolidays"):
        if not isinstance(preferences.get(key), list):
            preferences[key] = []
    installed = {name for name in catalog["art"] if (ART / name).is_file()}
    state = {} if check else read_object(STATE)
    boot_id = BOOT_ID.read_text().strip()
    local_date = clock_date()
    choose = SystemRandom().choice
    name, updated = select(catalog, preferences, state, boot_id, local_date, installed, choose)
    if name is None:
        return
    with open("/dev/fb0", "rb" if check else "r+b", buffering=0) as fb:
        info = bytearray(160)
        fcntl.ioctl(fb.fileno(), 0x4600, info, True)
        stride = int(Path("/sys/class/graphics/fb0/stride").read_text())
        width, height, pages = framebuffer_layout(info, stride)
        while name is not None:
            try:
                with Image.open(ART / name) as image:
                    data = fit(image, (width, height)).convert("RGBA").tobytes("raw", "BGRA", stride)
                break
            except OSError:
                installed.remove(name)
                name, updated = select(catalog, preferences, state, boot_id, local_date, installed, choose)
        if name is None:
            return
        if check:
            print(f"{width}x{height}, {pages} framebuffer page(s), {name}")
            return
        draw(fb, data, pages)
        save_state(STATE, updated)
        hold(fb, data, pages)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    main(parser.parse_args().check)
