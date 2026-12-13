"""Run one confirmed frame remote-access action outside the touchscreen request."""

from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import time
from uuid import uuid4


WORK_DIR = Path("/run/steveos-wifi-picker")
JOB = WORK_DIR / "caribou-remote-job.json"
LOCK = WORK_DIR / "caribou-remote-job.lock"
WORKER = "/usr/local/libexec/caribou-remote-job.py"
MENU = "/usr/local/libexec/caribou-remote-menu.py"
SETUP = "/usr/local/libexec/steveos-first-run.py"
UNIT = "caribou-remote-job.service"
JOB_TIMEOUT = 180
RESULT_TTL = 300
MAX_RECORD = 98304
FAILURE = "Could not finish the remote action. Refresh status before trying again."


@contextmanager
def job_lock():
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def job_id(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def read_job():
    try:
        with JOB.open("rb") as stream:
            raw = stream.read(MAX_RECORD + 1)
        if len(raw) > MAX_RECORD:
            return None
        record = json.loads(raw)
        if not isinstance(record, dict) or not job_id(record.get("id")):
            return None
        age = time.monotonic() - record["stamp"]
        if not math.isfinite(age) or age < 0:
            return None
        if record.get("phase") == "done":
            return record if age < RESULT_TTL and isinstance(record["result"], dict) else None
        if record.get("phase") in {"queued", "running"}:
            return record if age < JOB_TIMEOUT and isinstance(record["pending"], dict) else None
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        pass
    return None


def write_job(record):
    encoded = json.dumps(record, ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_RECORD:
        raise ValueError("Remote job record exceeds limit")
    fd, name = tempfile.mkstemp(prefix=".remote-job-", dir=WORK_DIR)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
        temporary.replace(JOB)
    finally:
        temporary.unlink(missing_ok=True)


def failed(draft):
    draft.clear()
    draft.update(step="remote", owner=False, status={}, message=FAILURE)


def attach(draft, record):
    if record["phase"] == "done":
        draft.clear()
        draft.update(record["result"])
        JOB.unlink(missing_ok=True)
        return True
    if draft.get("remoteJob") == record["id"]:
        return False
    draft.pop("pending", None)
    draft.pop("invite", None)
    draft["remoteJob"] = record["id"]
    return True


def launch_job(ident):
    subprocess.run([
        "/usr/bin/systemd-run", "--quiet", "--collect", "--no-block", "--unit=" + UNIT,
        "--property=RuntimeMaxSec=175s", "--property=TimeoutStopSec=3s", "--property=Restart=no",
        "--property=ProtectSystem=strict", "--property=ProtectHome=yes", "--property=PrivateTmp=yes",
        "--property=NoNewPrivileges=yes", "--property=UMask=0077",
        "--property=ReadWritePaths=" + str(WORK_DIR), "--property=RestrictAddressFamilies=AF_UNIX AF_INET",
        "--property=IPAddressDeny=any", "--property=IPAddressAllow=localhost",
        "--property=StandardOutput=null", "--property=StandardError=null",
        "/usr/bin/python3", "-I", "-B", WORKER, ident,
    ], check=True, timeout=5, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def start_remote_job(draft):
    pending = draft.get("pending")
    if not isinstance(pending, dict) or draft.get("step") != "remote" or draft.get("owner") is not True:
        return False
    try:
        with job_lock():
            if existing := read_job():
                return attach(draft, existing)
            ident = uuid4().hex
            record = {"id": ident, "phase": "queued", "stamp": time.monotonic(), "pending": pending}
            write_job(record)
            try:
                launch_job(ident)
            except (OSError, subprocess.SubprocessError):
                # Hold the lock until the request is committed or withdrawn. A
                # worker started as the launch command timed out cannot claim it.
                JOB.unlink(missing_ok=True)
                raise
            return attach(draft, record)
    except (OSError, ValueError, subprocess.SubprocessError):
        failed(draft)
        return True


def poll_remote_job(draft):
    try:
        with job_lock():
            if record := read_job():
                return attach(draft, record)
            JOB.unlink(missing_ok=True)
    except OSError:
        pass
    if "remoteJob" in draft:
        failed(draft)
        return True
    return False


def run_job(ident):
    if not job_id(ident):
        return
    with job_lock():
        record = read_job()
        if not record or record["id"] != ident or record["phase"] != "queued":
            return
        record["phase"] = "running"
        write_job(record)
    draft = {"step": "remote", "owner": True, "status": {}, "pending": record["pending"]}
    try:
        settings_api = runpy.run_path(SETUP)["frame_settings_api"]

        def api(path, payload=None):
            return settings_api(path, payload, timeout=130 if payload is not None else 15)

        runpy.run_path(MENU)["tap"](draft, "yes", api)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        failed(draft)
    with job_lock():
        current = read_job()
        if current and current["id"] == ident and current["phase"] == "running":
            write_job({"id": ident, "phase": "done", "stamp": time.monotonic(), "result": draft})


if __name__ == "__main__" and len(sys.argv) == 2:
    run_job(sys.argv[1])
