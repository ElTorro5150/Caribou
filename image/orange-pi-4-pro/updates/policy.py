"""Decision logic, independent of APT, the filesystem and system services."""
from datetime import datetime, timedelta

# A missing or ambiguous wake boundary is never treated as extra install time.
WAKE_MARGIN = 20 * 60
GRACE = 15 * 60


def boundaries(zone, day, clock):
    naive = datetime.fromisoformat(day.isoformat() + "T" + clock)
    stamps = {int(naive.replace(tzinfo=zone, fold=fold).timestamp()) for fold in (0, 1)}
    return sorted(s for s in stamps if datetime.fromtimestamp(s, zone).replace(tzinfo=None) == naive)


def window(now, zone, clocks):
    """Return the current or next usable sleep interval in absolute seconds."""
    if not clocks:
        return None
    sleep, wake = clocks
    def seconds(clock):
        h, m = map(int, clock.split(":"))
        return 3600 * h + 60 * m

    if (seconds(wake) - seconds(sleep)) % 86400 <= WAKE_MARGIN + 60:
        return None
    day = datetime.fromtimestamp(now, zone).date()
    for delta in (-1, 0, 1, 2):
        start = day + timedelta(days=delta)
        first = boundaries(zone, start, sleep)
        last = boundaries(zone, start + timedelta(days=int(wake < sleep)), wake)
        if first and last and last[0] - max(now, first[-1]) > WAKE_MARGIN:
            return first[-1], last[0]
    return None


def asleep(status, now, boot, zone):
    if not isinstance(status, dict):
        return False
    stamp = status.get("updatedAt")
    return (bool(boot) and status.get("bootId") == boot and type(stamp) is int
            and 0 <= now - stamp <= 150 and status.get("applied") is True
            and status.get("screenAwake") is False and status.get("timezone") == zone.key
            and not status.get("error") and not status.get("temporaryWake")
            and not status.get("localRecoveryActive"))


def select(data, now, zone, span, dark):
    """A check never grants permission to install. Each sleep interval runs once."""
    if data.get("job"):
        if not 0 <= now - data.get("requested", 0) < GRACE:
            return "missed"
        return data["job"]
    due = data.get("due", 0)
    if due:
        if (datetime.fromtimestamp(due, zone).strftime("%Y-%m-%dT%H:%M") != data.get("local")
                or now >= due + GRACE):
            return "missed"
        if now >= due:
            return "chosen"
    if now < data.get("retry", 0):
        return ""
    if span and not due and not data.get("decision") and span[0] <= now and data.get("window") != span[0] and dark:
        return "auto"
    # Check even if a scheduled display never sleeps, without installing while awake.
    last = data.get("checked", 0)
    if not span or due or data.get("decision"):
        return "check" if now - last >= 86400 else ""
    if now - data.get("first", now) >= 90000 and now - last >= 90000:
        return "check"
    return ""


def next_time(data, now, zone, span):
    if data.get("job"):
        return 0
    if data.get("due"):
        return data["due"]
    if data.get("retry", 0) > now and (not span or span[0] <= data["retry"] < span[1] - WAKE_MARGIN):
        return data["retry"]
    if span and not data.get("decision"):
        if span[0] > now:
            return span[0]
        if data.get("window") != span[0]:
            return 0  # Waiting for the display to actually sleep.
        day = datetime.fromtimestamp(span[0], zone)
        for days in (1, 2):
            times = boundaries(zone, day.date() + timedelta(days=days), day.strftime("%H:%M"))
            if times:
                return times[-1]
    return data.get("checked", now) + 86400


def describe(data, now, span, reboot):
    count = data.get("count", 0)
    held = data.get("held", 0)
    if data.get("error"):
        return "error", data["error"], True
    if data.get("decision"):
        if not count:
            return "review", "Update paused. Choose Check Now to refresh the package list.", True
        return "review", "Update paused. Update now or choose a new time.", True
    if data.get("due"):
        return "scheduled", "Security update scheduled.", reboot or bool(held)
    if held and count == held:
        return "review", "Remaining packages need manual review. Check for a Caribou release.", True
    if held:
        return "review", f"{held} held for review. Other Debian fixes can install separately.", True
    if count:
        if span and now - data.get("pendingSince", now) < 90000:
            return "pending", "Debian fixes will install while the screen sleeps.", reboot
        return "pending", "Debian fixes available. Update now or choose a time.", True
    if reboot:
        return "reboot", "Restart the frame to finish applying updates.", True
    if not data.get("checked"):
        if span and not data.get("decision"):
            return "idle", "Automatic checks run while the screen sleeps.", False
        return "idle", "Waiting for the first security check.", False
    if now - data["checked"] > 2 * 86400:
        return "review", "Debian check overdue. Check the connection and retry.", True
    return "current", "No pending Debian security updates.", False
