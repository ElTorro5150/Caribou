import datetime as dt
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

SCHEDULE = Path("/etc/steveos/display-schedule.json")
DPMS = Path("/sys/class/drm/card0-HDMI-A-1/dpms")
STATUS = Path("/run/steve-display-control/status.json")
UNIT = "steve-display-schedule.service"
BACKEND = "/usr/local/libexec/steve-hdmi-power"


def run(*args):
    subprocess.run(args, check=True, timeout=20)


def write(contents):
    tmp = SCHEDULE.with_name(".display-schedule-smoke.tmp")
    with tmp.open("xb") as handle:
        handle.write(contents)
    os.replace(tmp, SCHEDULE)


def interrupted(*_):
    raise KeyboardInterrupt


def main():
    if os.geteuid() or sys.argv[1:] not in (["auto"], ["tap"]):
        raise SystemExit("Run with sudo and choose auto or tap.")
    old = SCHEDULE.read_bytes()
    config = json.loads(old)
    if config.get("enabled") is not False or DPMS.read_text().strip() != "On":
        raise SystemExit("The test requires a disabled schedule and HDMI On.")
    zone = ZoneInfo(config["timezone"])
    now = dt.datetime.now(zone)
    sleep_at = (now + dt.timedelta(minutes=1)).strftime("%H:%M")
    wake_at = (now + dt.timedelta(minutes=3)).strftime("%H:%M")
    config.update(enabled=True, sleepTime=sleep_at, wakeTime=wake_at)
    print(f"Test schedule: sleep {sleep_at}, wake {wake_at} ({zone}).", flush=True)
    print("Leave the panel untouched." if sys.argv[1] == "auto"
          else "Once the No HDMI box clears, tap once.", flush=True)
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, interrupted)
    write((json.dumps(config) + "\n").encode())
    try:
        deadline = time.monotonic() + 250
        slept = False
        while time.monotonic() < deadline:
            state = DPMS.read_text().strip()
            if state == "Off" and not slept:
                slept = True
                print("HDMI Off from the schedule.", flush=True)
            if slept and state == "On":
                time.sleep(1)
                status = json.loads(STATUS.read_text())
                if status.get("applied") and status.get("screenAwake") is True:
                    actual = "tap" if status.get("temporaryWake") else "auto"
                    print(f"HDMI On; scheduler wake reason: {actual}.", flush=True)
                    if actual != sys.argv[1]:
                        raise SystemExit("Wake did not match the selected test.")
                    return
            time.sleep(0.5)
        raise SystemExit("Timed out without a complete scheduled sleep/wake cycle.")
    finally:
        write(old)
        run(BACKEND, "-s", "1")
        run("systemctl", "start", UNIT)
        print("Original disabled schedule restored.", flush=True)


if __name__ == "__main__":
    main()
