"""Native Status, Support Diagnostics, and System views backed by CSMP."""

from datetime import datetime, timezone
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


ROUTES = {"status": "/api/status", "support": "/api/support", "system": "/api/system-control"}
SUPPORT_EXPORT = "/internal/touch/support-export"
WIFI_STRENGTH = "/internal/touch/wifi-strength"
WIFI_STYLES = {"percent": "Percent", "bars": "Wi-Fi bars", "bar": "Level bar"}
STATUS_TABS = ("Overview", "Network", "Storage", "Backups")
PAGE_SIZE = 6
MAX_ROWS = 24
PARTITIONS_PER_PAGE = 5
UNAVAILABLE = "Unavailable"
API_ERRORS = (OSError, ValueError, RuntimeError)
RESTARTS = {
    "restart-frameos": ("Restart FrameOS", "Restart", "The slideshow will briefly go offline."),
    "restart-uploader": (
        "Restart Uploader", "Restart Uploader", "Finish any uploads first. The slideshow keeps running.",
    ),
}


def shorten(value, limit):
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if len(text) > limit:
        return text[:limit - 1].rstrip() + "…"
    return text or UNAVAILABLE


def mapping(value):
    return value if isinstance(value, dict) else {}


def size(value):
    if type(value) is not int or value < 0:
        return UNAVAILABLE
    amount = value
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if amount < 1024 or unit == "TiB":
            return f"{amount:.1f} {unit}" if unit != "B" else f"{amount} B"
        amount /= 1024


def duration(value, *, uptime=False):
    if type(value) is not int or value < 0:
        return UNAVAILABLE
    if uptime:
        days, rest = divmod(value, 86400)
        hours, minutes = divmod(rest // 60, 60)
        return f"{days}d {hours}h {minutes}m" if days else f"{hours}h {minutes}m"
    return f"{value // 60} min" if value >= 60 and value % 60 == 0 else f"{value} sec"


def date_label(value, zone=None):
    if value is None:
        return "None recorded"
    try:
        if zone is None:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is None:
                return UNAVAILABLE
            return stamp.astimezone().strftime("%Y-%m-%d %H:%M")
        try:
            schedule_zone = timezone.utc if zone == "UTC" else ZoneInfo(zone)
        except ZoneInfoNotFoundError:
            return UNAVAILABLE
        return datetime.fromtimestamp(value, schedule_zone).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, TypeError, ValueError):
        return UNAVAILABLE


def status_pages(response):
    frame = mapping(response.get("frameos"))
    photos = mapping(response.get("photos"))
    display = mapping(response.get("display"))
    uploader = mapping(response.get("uploader"))
    backups = mapping(response.get("backups"))
    network = mapping(response.get("network"))
    zone = display.get("timezone") or "UTC"
    screen = (UNAVAILABLE if not display.get("ready") else "Needs attention" if not display.get("applied")
              else {True: "On", False: "Off"}.get(display.get("screenAwake"), "Automatic control off"))
    count = photos.get("count")
    count_label = str(count) if type(count) is int and count >= 0 else UNAVAILABLE
    overview = [
        ("FrameOS", "Online" if frame.get("available") else UNAVAILABLE),
        ("Uploader", "Online" if uploader.get("available") else UNAVAILABLE),
        ("Current screen", frame.get("sceneName")),
        ("Screen power", screen),
        ("Slideshow interval", duration(frame.get("slideshowInterval"))),
        ("Photos", count_label),
        ("Photo storage", size(photos.get("bytes"))),
        ("Free photo storage", size(mapping(response.get("storage")).get("freeBytes"))),
        ("Uptime", duration(response.get("uptimeSeconds"), uptime=True)),
        ("Last upload", date_label(response.get("lastUploadAt"), zone)),
    ]
    network_rows = [
        (shorten(entry.get("label") or entry.get("interface"), 24), entry.get("address"))
        for entry in network.get("addresses", [])[:MAX_ROWS] if isinstance(entry, dict)
    ] if network.get("available") else []
    if not network_rows:
        network_rows = [("Network addresses", "None reported" if network.get("available") else UNAVAILABLE)]
    backup_count = backups.get("count")
    backup_collection = UNAVAILABLE
    if type(backup_count) is int and backup_count >= 0:
        backup_collection = f"{backup_count} bundles · {size(backups.get('bytes'))}"
        if type(backups.get("retainedLimit")) is int:
            backup_collection += f" · Keeps newest {backups['retainedLimit']}"
    backup_health = UNAVAILABLE
    if backups.get("available"):
        backup_health = backups.get("issue") or ("Backup in progress" if backups.get("running") else "Ready")
    backup_rows = [
        ("Nightly backups", backup_health),
        ("Schedule time zone", zone),
        ("Last backup", date_label(backups.get("lastBackupAt"), zone)),
        ("Next backup", date_label(backups.get("nextRunAt"), zone) if backups.get("timerActive") else "Not scheduled"),
        ("Backup collection", backup_collection),
    ]
    return {"Overview": overview, "Network": network_rows, "Backups": backup_rows}


def drive_pages(inventory):
    drives = {}
    for volume in inventory.get("drives", [])[:256]:
        if not isinstance(volume, dict) or volume.get("state") == "disconnected":
            continue
        key = volume.get("driveId") or volume.get("id") or volume.get("label")
        if not isinstance(key, str) or not key:
            continue
        drive = drives.setdefault(key, {
            "label": shorten(volume.get("driveLabel") or volume.get("label"), 31),
            "capacity": volume.get("driveBytes"), "partitions": [], "used": 0, "free": 0,
            "system": False, "lowSpace": [],
        })
        system = volume.get("system") is True
        drive["system"] |= system
        part = volume.get("partition")
        title = f"Partition {part}" if part else "Filesystem"
        if system:
            title += " (system)"
        used, free = volume.get("usedBytes"), volume.get("freeBytes")
        if (volume.get("state") == "mounted" and all(type(n) is int and n >= 0 for n in (used, free))
                and 0 < used + free == volume.get("totalBytes")):
            drive["used"] += used
            drive["free"] += free
            detail = f"{size(used)} used / {size(free)} free"
            # Filesystem free space includes blocks reserved for root. Warn for
            # each mount independently, before rounding the chart percentage.
            available = volume.get("availableBytes")
            if type(available) is int and 0 <= available <= free and available * 10 <= used + free:
                drive["lowSpace"].append((len(drive["partitions"]), title, system))
                detail = f"{size(used)} used / {size(available)} available"
        elif volume.get("state") == "unmounted":
            capacity = volume.get("deviceBytes")
            detail = f"{size(capacity)} / Not mounted" if type(capacity) is int else "Not mounted"
        else:
            detail = "Usage unavailable"
        drive["partitions"].append(f"{title}: {detail}")
    return sorted(drives.values(), key=lambda drive: not drive["system"])


def diagnostics_rows(response):
    health = mapping(response.get("diagnostics"))
    wifi = mapping(health.get("wifi"))
    services = mapping(health.get("services"))
    signal = wifi.get("signalDbm")
    percent = wifi.get("signalPercent")
    if type(signal) is int and -130 <= signal <= -1:
        network = f"{signal} dBm"
    elif type(percent) is int and 0 <= percent <= 100:
        network = f"Connected · {percent}%"
    else:
        network = {"connected": "Connected · no signal reading", "disconnected": "Disconnected"}.get(
            wifi.get("state"), "Not reported",
        )
    service_labels = {"active": "Running", "inactive": "Stopped", "failed": "Failed",
                      "activating": "Starting", "deactivating": "Stopping"}
    return [
        ("Internet", {"online": "Online", "portal-or-limited": "Limited · try Wi-Fi → Guest Sign-in"}.get(
            health.get("internet"), "Could not verify",
        )),
        ("Wi-Fi signal", network),
        ("Slideshow service", service_labels.get(services.get("slideshow"), UNAVAILABLE)),
        ("Uploader service", service_labels.get(services.get("uploader"), UNAVAILABLE)),
        ("Web service", service_labels.get(services.get("web"), UNAVAILABLE)),
        ("FrameOS build", health.get("build")),
        ("Last weather update", date_label(health.get("lastWeatherUpdateAt"))),
        ("Last checked", date_label(health.get("checkedAt"))),
    ]


def wifi_sample(reply):
    sample = mapping(reply)
    style, mirror = sample.get("style"), sample.get("mirror")
    if not isinstance(style, str) or style not in WIFI_STYLES or type(mirror) is not bool:
        raise ValueError("Unavailable Wi-Fi display settings")
    connected, percent = sample.get("connected"), sample.get("percent")
    if type(connected) is not bool:
        connected = None
    if not connected or type(percent) is not int or not 0 <= percent <= 100:
        percent = None
    return dict(style=style, mirror=mirror, connected=connected, percent=percent)


def poll(state, api):
    """Refresh only the visible Wi-Fi reading, preserving address and disk pages."""
    if state["step"] != "status" or state["tab"] != "Network":
        return False
    try:
        state["wifiStrength"] = wifi_sample(api(WIFI_STRENGTH, timeout=2))
        return True
    except API_ERRORS:
        # A missed sample invalidates the signal, not the last confirmed preferences.
        if state.get("wifiStrength"):
            state["wifiStrength"].update(connected=None, percent=None)
        return False


def change_wifi_display(state, action, api):
    # A tap can arrive with an older saved page than the last automatic read.
    # Read before merging the change so the other preference survives.
    if not poll(state, api):
        state["message"] = "Wi-Fi display settings unavailable. Try Refresh."
        return
    sample = state["wifiStrength"]
    style, mirror = sample["style"], sample["mirror"]
    if action == "wifi-mirror":
        mirror = not mirror
    else:
        style = action.removeprefix("wifi-")
        if style == sample["style"]:
            return
    try:
        saved = wifi_sample(api(WIFI_STRENGTH, {"style": style, "mirror": mirror}, timeout=2))
        if saved["style"] != style or saved["mirror"] != mirror:
            raise ValueError("Unconfirmed Wi-Fi display settings")
        state["wifiStrength"] = saved
    except API_ERRORS:
        state["message"] = "Could not confirm the Wi-Fi display change. Try Refresh."


def refresh(state, api):
    section = state["step"]
    try:
        response = api(ROUTES[section])
    except API_ERRORS:
        if section == "system":
            state["actions"] = []
        state["message"] = "Could not refresh. Try again."
        return
    if section == "status":
        inventory = mapping(response.get("drives"))
        drives = drive_pages(inventory)
        pages = status_pages(response)
        page = min(state["page"], (len(pages["Network"]) - 1) // PAGE_SIZE) if state["tab"] == "Network" else 0
        state.update(pages=pages, drives=drives, page=page, partitionPage=0,
                     storageAvailable=inventory.get("available") is True)
    elif section == "support":
        state["rows"] = diagnostics_rows(response)
    else:
        allow = response.get("actions") or []
        state["actions"] = [action for action in RESTARTS if response.get("ready") is True and action in allow]


def initial(section, api):
    if section not in ROUTES:
        raise ValueError("Unknown system information page")
    state = {"step": section}
    if section == "status":
        state.update(tab="Overview", page=0)
    refresh(state, api)
    return state


def lines_for(rows, *, columns=1):
    lines = []
    limit = 82 if columns == 1 else 44
    for index, (label, value) in enumerate(rows):
        heading = shorten(label, 30)
        text = f"{heading}: {shorten(value, limit - len(heading))}"
        x = 32 + 624 * (index % columns)
        y = 362 + 48 * (index // columns)
        lines.append([x, y, text, 588 if columns == 2 else 1216])
    return lines


def cooldown(state):
    return time.monotonic() < state.get("cooldownUntil", 0)


def view(state):
    section = state["step"]
    message = state.get("message") or ""
    buttons, lines = [], []
    drive_summary = None
    sample = None
    confirmation = state.get("confirmation")

    def button(x, y, width, label, action, *, selected=False, disabled=False, height=64):
        buttons.append([x, y, width, height, label, action, selected, disabled])

    if section == "status":
        title, description = "Status", "Frame health, network addresses, storage, and backups."
        tab = state["tab"]
        for index, label in enumerate(STATUS_TABS):
            button(32 + index * 306, 258, 288, label, f"tab-{label.lower()}", selected=label == tab)
        if tab == "Storage":
            drives = state.get("drives", [])
            index = state["page"]
            if drives:
                drive = drives[index]
                description = f"Drive {index + 1} of {len(drives)}"
                if type(drive["capacity"]) is int:
                    description += f"  |  {size(drive['capacity'])} device capacity"
                start = state["partitionPage"] * PARTITIONS_PER_PAGE
                partitions = drive["partitions"]
                lines = [[490, 400 + i * 43, label, 750]
                         for i, label in enumerate(partitions[start:start + PARTITIONS_PER_PAGE])]
                total = drive["used"] + drive["free"]
                drive_summary = {"label": drive["label"],
                                 "percent": round(100 * drive["used"] / total, 1) if total else None,
                                 "usage": f"{size(drive['used'])} used / {size(drive['free'])} free"}
                low = drive.get("lowSpace", [])
                if low:
                    visible = [entry for entry in low if start <= entry[0] < start + PARTITIONS_PER_PAGE]
                    title = max(visible or low, key=lambda entry: entry[2])[1]
                    warning = f"Low space on {title}"
                    if len(low) > 1:
                        warning += f" and {len(low) - 1} more"
                    drive_summary.update(warning=warning, lowRows=[entry[0] - start for entry in visible])
                if len(partitions) > PARTITIONS_PER_PAGE:
                    button(490, 597, 286, "Earlier Partitions", "parts-previous", disabled=start == 0)
                    button(808, 597, 280, "More Partitions", "parts-next",
                           disabled=start + PARTITIONS_PER_PAGE >= len(partitions))
                if len(drives) > 1:
                    button(365, 680, 246, "Previous Drive", "previous", disabled=index == 0)
                    button(641, 680, 241, "Next Drive", "next", disabled=index + 1 >= len(drives))
            else:
                description = ("No storage drives reported." if state.get("storageAvailable")
                               else "Storage information unavailable.")
        else:
            rows = state.get("pages", {}).get(tab, [])
            wide = tab != "Overview"
            start = state["page"] * PAGE_SIZE if wide else 0
            shown = rows[start:start + PAGE_SIZE] if wide else rows
            if tab == "Network":
                description = "Wi-Fi strength updates every five seconds. Choose a display style."
                for index, (label, address) in enumerate(shown):
                    value = shorten(address, 42)
                    caption = f"{label}: {value}"
                    # Keep long addresses intact and out of the signal widget.
                    lines.append([32, 362 + 48 * index, caption if len(caption) <= 42 else value, 604])
                known = state.get("wifiStrength")
                sample = known or dict(style="bars", mirror=False, connected=None, percent=None)
                for index, (style, label) in enumerate(WIFI_STYLES.items()):
                    button(660 + index * 201, 480, 186, label, "wifi-" + style,
                           selected=known is not None and sample["style"] == style)
                mirror = sample["mirror"]
                mode = ("On" if mirror else "Off") if known else UNAVAILABLE
                button(660, 562, 588, "Show on slideshow · " + mode,
                       "wifi-mirror", selected=mirror, height=70)
            else:
                lines = lines_for(shown, columns=1 if wide else 2)
            if wide and len(rows) > PAGE_SIZE:
                button(390, 680, 195, "Previous", "previous", disabled=start == 0)
                button(604, 680, 195, "Next", "next", disabled=start + PAGE_SIZE >= len(rows))
    elif section == "support":
        title, description = "Support Diagnostics", "Check service and connection health or save a private report."
        lines = lines_for(state.get("rows", []), columns=2)
        lines.append([32, 584, "The report excludes photos, passwords, keys, and device or network details."])
        button(462, 680, 342, "Save Support Report", "export")
    elif confirmation:
        title, description = RESTARTS[confirmation][0], RESTARTS[confirmation][2]
        lines = [[32, 362, f"{title} now?"]]
        button(32, 680, 275, "No, Cancel", "cancel")
        button(944, 680, 304, "Yes, Restart", "confirm", disabled=cooldown(state))
        return {"title": title, "description": description, "message": message, "buttons": buttons, "lines": lines}
    else:
        title, description = "System", "Restart the slideshow or photo uploader service."
        available = state.get("actions", [])
        for index, (action, (label, _, detail)) in enumerate(RESTARTS.items()):
            button(32, 295 + 128 * index, 374, label, action, disabled=action not in available or cooldown(state))
            lines.append([437, 334 + 128 * index, detail])
        if cooldown(state):
            message = message or "Controls pause for one minute after a restart."
        elif not available:
            message = message or "Service restart controls are unavailable."
    button(32, 680, 310, "Back to Settings", "back-settings")
    button(944, 680, 304, "Refresh", "refresh")
    page = {"title": title, "description": description, "message": message,
            "buttons": buttons, "lines": lines, "driveSummary": drive_summary}
    if sample is not None:
        page["wifiStrength"] = sample
    return page


def restart(state, api):
    action = state.pop("confirmation")
    refresh(state, api)
    if action not in state["actions"]:
        state["message"] = "That service restart is unavailable."
        return
    try:
        result = api(ROUTES["system"], {"action": action, "confirmation": RESTARTS[action][1]})
        if result.get("ok") is not True or result.get("action") != action:
            raise ValueError("Unconfirmed service restart")
    except API_ERRORS as error:
        if getattr(error, "code", None) == 429:
            state["cooldownUntil"] = time.monotonic() + 60
            state["message"] = "Controls are temporarily paused. Try again in one minute."
        else:
            state["message"] = "Restart could not be confirmed. Refresh before trying again."
        return
    state["cooldownUntil"] = time.monotonic() + 60
    state["message"] = ("FrameOS restarted. Controls pause for one minute." if action == "restart-frameos"
                        else "Uploader restart requested. It may take a few seconds to reconnect.")


def tap(state, action, api):
    if not any(button[5] == action and not button[7] for button in view(state)["buttons"]):
        return
    state.pop("message", None)
    if action == "refresh":
        refresh(state, api)
        poll(state, api)
    elif action.startswith("tab-"):
        state.update(tab=action.removeprefix("tab-").title(), page=0, partitionPage=0)
        poll(state, api)
    elif action.startswith("wifi-"):
        change_wifi_display(state, action, api)
    elif action in ("previous", "next"):
        state.update(page=state["page"] + (1 if action == "next" else -1), partitionPage=0)
        # The timer updates only the renderer. Do not resurrect the last
        # saved tap's reading when paging through addresses.
        poll(state, api)
    elif action in ("parts-previous", "parts-next"):
        state["partitionPage"] += 1 if action == "parts-next" else -1
    elif action == "export":
        try:
            filename = api(SUPPORT_EXPORT, {}).get("filename")
            if not isinstance(filename, str) or not filename or any(char in filename for char in ("/", "\\")):
                raise ValueError("Unexpected support report name")
            state["message"] = "Support report saved as " + shorten(filename, 48) + "."
        except API_ERRORS:
            state["message"] = "Could not save the support report. Try again."
    elif action in RESTARTS:
        state["confirmation"] = action
    elif action == "cancel":
        state.pop("confirmation")
    elif action == "confirm":
        restart(state, api)
