"""One timer tick. Only the fixed, local APT adapter can change packages."""
from pathlib import Path
import os
import runpy
import subprocess
import time

HERE = Path(__file__).resolve().parent
client = runpy.run_path(str(HERE / "client.py"))
policy = runpy.run_path(str(HERE / "policy.py"))
debian = runpy.run_path(str(HERE / "debian.py"))
ROOT = client["ROOT"]
DISPLAY = Path("/run/steve-display-control/status.json")
BOOT = Path("/proc/sys/kernel/random/boot_id")
MARKER = Path("/run/caribou-updates/installing")
PORTAL = Path("/run/steveos-portal/display-claimed")
RESTORE = Path("/var/lib/caribou-restore/request")


def dark(now, zone):
    try:
        return policy["asleep"](client["read"](DISPLAY), now, BOOT.read_text().strip(), zone)
    except (OSError, ValueError, KeyError):
        return False


def blocked():
    if PORTAL.exists() or RESTORE.exists() or client["PENDING"].exists() or not client["READY"].is_file():
        return True
    # Reject shutdown, startup, a backup in progress or unavailable systemd.
    state = subprocess.run(["/usr/bin/systemctl", "is-system-running"], text=True,
                           capture_output=True, timeout=10)
    if state.stdout.strip() not in ("running", "degraded"):
        return True
    backup = subprocess.run(["/usr/bin/systemctl", "show", "steve-backup.service",
                             "--property=ActiveState", "--value"], text=True,
                            check=True, capture_output=True, timeout=10)
    return backup.stdout.strip() not in ("inactive", "failed")


def allowed(job, data, now, old_span):
    if blocked():
        return False
    if job == "now":
        return 0 <= now - data["requested"] < policy["GRACE"]
    zone, clocks = client["settings"]()
    if job == "chosen":
        return (0 <= now - data["due"] < policy["GRACE"]
                and client["stamp"](data["due"], zone).replace(" ", "T") == data["local"])
    return (job == "auto" and old_span and old_span[0] <= now
            and policy["window"](now, zone, clocks) == old_span and dark(now, zone))


def publish(data, now, zone, span, busy=None):
    reboot = client["REBOOT"].is_file()
    if busy:
        state, message, attention = busy, ("Checking Debian security updates." if busy == "checking"
                                            else "Installing updates. Leave the frame powered on."), False
    else:
        state, message, attention = policy["describe"](data, now, span, reboot)
    out = client["public"](state, message, attention, data.get("count", 0),
                           client["stamp"](data.get("checked"), zone),
                           client["stamp"](policy["next_time"](data, now, zone, span), zone)
                           if not busy else "", reboot)
    if client["status"]() != out or not (ROOT / "status.json").exists():
        client["save"](ROOT / "status.json", out, 0o644)
    return out


def failure(data, now, reason):
    attempts = min(5, data.get("failures", 0) + 1)
    data.update(failures=attempts, retry=now + min(21600, 900 * 2 ** (attempts - 1)), error=reason)


def execute(data, job, now, zone, span, clock):
    if job == "missed":
        data.update(job="", due=0, local="", decision=True)
        return
    if blocked():
        return
    # Consume the one-shot request before doing any package work. Never replay
    # an interrupted install automatically after power loss.
    data.update(job="", active=job, error="")
    client["save"](ROOT / "state.json", data)
    publish(data, now, zone, span, "checking")
    debian["refresh"]()
    count, held = debian["inventory"]()
    now = clock()
    data.update(count=count, held=held, checked=now, failures=0, retry=0)
    if count:
        data.setdefault("pendingSince", now)
    else:
        data.pop("pendingSince", None)
        data["decision"] = False
    if job == "check":
        return
    if count > held:
        if not allowed(job, data, now, span):
            if job != "auto":
                data.update(due=0, local="", decision=True)
            return
        data["active"] = "installing"
        client["save"](ROOT / "state.json", data)
        MARKER.touch(mode=0o644, exist_ok=False)
        try:
            # The sign-in launcher checks MARKER after it claims the display too.
            if PORTAL.exists():
                if job != "auto":
                    data.update(due=0, local="", decision=True)
                return
            publish(data, now, zone, span, "installing")
            debian["install"]()
            count, held = debian["inventory"]()
            # A conffile decision, hold or dependency problem cannot silently pass.
            data.update(count=count, held=count, checked=clock())
            if not count:
                data.pop("pendingSince", None)
        finally:
            MARKER.unlink(missing_ok=True)
    data.update(due=0, local="", decision=False)
    if job == "auto":
        data["window"] = span[0]


def tick(clock=lambda: int(time.time())):
    now = clock()
    zone, clocks = client["settings"]()
    span = policy["window"](now, zone, clocks)
    data = client["read"](ROOT / "state.json", {})
    before = dict(data)
    data.setdefault("first", now)
    # A clock corrected after boot must not suppress future checks indefinitely.
    if any(data.get(key, 0) > now + 300 for key in ("first", "checked")):
        data.update(first=now, checked=0, retry=0, window=0, due=0, local="", decision=True)
        data.pop("pendingSince", None)
    job = ""
    if data.pop("active", None):
        data.update(job="", due=0, local="", decision=True)
        failure(data, now, "Update interrupted. Check the frame before retrying.")
    else:
        job = policy["select"](data, now, zone, span, bool(span and span[0] <= now and dark(now, zone)))
        if job:
            try:
                execute(data, job, now, zone, span, clock)
            except Exception as exc:
                installing = data.get("active") == "installing"
                print("Security update failed:", type(exc).__name__, flush=True)
                data.update(job="")
                if job == "chosen" or installing:
                    data.update(due=0, local="", decision=True)
                failure(data, clock(), "Install incomplete. Review the update log." if installing else
                        "Cannot verify Debian updates. Check the network and retry.")
            data.pop("active", None)
    # Clear the durable in-progress marker even when the inventory is unchanged.
    if before != data or job and not data.get("job"):
        client["save"](ROOT / "state.json", data)
    now = clock()
    return publish(data, now, zone, policy["window"](now, zone, clocks))


def main():
    if os.geteuid() != 0:
        raise PermissionError("The updater requires the system service.")
    try:
        with client["transaction"]():
            try:
                tick()
            except Exception:
                client["save"](ROOT / "status.json",
                               client["public"]("error", "Update service needs attention.", True), 0o644)
                raise
    except BlockingIOError:
        pass  # The local menu owns the lock briefly. The next tick will run.


if __name__ == "__main__":
    main()
