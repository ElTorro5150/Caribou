"""Save and restore an owner-selected working Wi-Fi connection on Caribou."""

import argparse
import base64
import configparser
import fcntl
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from settings_store import atomic, private_dir, read_file, safe_parents

STATE = Path("/var/lib/caribou-wifi-recovery")
BASELINE = STATE / "known-good.json"
JOURNAL = STATE / "attempt.json"
STATUS = Path("/run/caribou-wifi-recovery/status.json")
PROFILES = Path("/etc/NetworkManager/system-connections")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def nm(*arguments, timeout=8):
    return subprocess.run(["/usr/bin/nmcli", *arguments], check=True, capture_output=True,
                          text=True, timeout=timeout, env={"LC_ALL": "C"}).stdout.strip()


def profile(data):
    if len(data) > 65536:
        raise ValueError("Wi-Fi keyfile exceeds the recovery limit")
    keyfile = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    keyfile.optionxform = str
    keyfile.read_string(data.decode("utf-8"))
    connection = keyfile["connection"]
    wireless = "wifi" if keyfile.has_section("wifi") else "802-11-wireless"
    security = "wifi-security" if keyfile.has_section("wifi-security") else "802-11-wireless-security"
    if (connection["type"] not in {"wifi", "802-11-wireless"}
            or connection.get("interface-name", "wlan0") not in {"", "wlan0"}
            or not UUID.fullmatch(connection["uuid"])
            or keyfile[wireless].get("mode", "infrastructure") != "infrastructure"
            or not keyfile[wireless].get("ssid")):
        raise ValueError("Only a persistent Wi-Fi client profile can be saved")
    if keyfile.has_section(security):
        settings = keyfile[security]
        if (settings.get("key-mgmt") not in {"wpa-psk", "sae"} or not settings.get("psk")
                or settings.get("psk-flags", "0") != "0"):
            raise ValueError("The current Wi-Fi password is not saved in the keyfile")
    return keyfile


def active_wifi(*, require_address=False):
    value = nm("-g", "GENERAL.CON-UUID", "device", "show", "wlan0")
    if not UUID.fullmatch(value):
        return None
    if require_address:
        import ipaddress
        for entry in nm("-g", "IP4.ADDRESS", "device", "show", "wlan0").splitlines():
            try:
                address = ipaddress.IPv4Interface(entry).ip
            except ValueError:
                continue
            if not (address.is_unspecified or address.is_loopback or address.is_link_local):
                return value
        return None
    return value


def report(state):
    atomic(STATUS, (json.dumps({"state": state}) + "\n").encode(), mode=0o644)


def capture():
    connected = active_wifi(require_address=True)
    if not connected:
        raise ValueError("Connect to a working Wi-Fi network before saving")
    safe_parents(PROFILES, Path("/"), 0)
    matches = []
    for path in sorted(PROFILES.glob("*.nmconnection")):
        try:
            data, _ = read_file(path, 0, private=True)
            if profile(data)["connection"]["uuid"] == connected:
                matches.append(data)
        except (OSError, ValueError, KeyError, configparser.Error):
            continue
    if len(matches) != 1 or active_wifi(require_address=True) != connected:
        raise ValueError("Exactly one stable saved Wi-Fi profile is required")
    atomic(BASELINE, json.dumps({"schema": 1, "profile": base64.b64encode(matches[0]).decode()}).encode())


def candidate_path(identifier):
    if not UUID.fullmatch(identifier):
        raise ValueError("Invalid Wi-Fi recovery candidate")
    return PROFILES / f"caribou-recovered-{identifier}.nmconnection"


def same_network(first, second):
    return all(
        dict(first[group]) == dict(second[group]) for group in first.sections() if group != "connection"
    ) and set(first.sections()) == set(second.sections())


def restore():
    state = json.loads(read_file(BASELINE, 0, private=True)[0])
    if set(state) != {"schema", "profile"} or state["schema"] != 1:
        raise ValueError("Invalid saved Wi-Fi profile")
    saved = profile(base64.b64decode(state["profile"], validate=True))
    previous = active_wifi()
    safe_parents(PROFILES, Path("/"), 0)
    if previous is not None and active_wifi(require_address=True) == previous:
        for path in PROFILES.glob("*.nmconnection"):
            try:
                current = profile(read_file(path, 0, private=True)[0])
                if current["connection"]["uuid"] == previous and same_network(saved, current):
                    return
            except (OSError, ValueError, KeyError, configparser.Error):
                continue
    identifier = str(uuid4())
    path = candidate_path(identifier)
    if path.exists() or path.is_symlink() or JOURNAL.exists() or JOURNAL.is_symlink():
        raise ValueError("Clear the previous Wi-Fi recovery attempt first")
    saved["connection"].update(id=f"Caribou saved Wi-Fi {identifier[:8]}", uuid=identifier,
                               autoconnect="false", **{"interface-name": "wlan0"})
    output = io.StringIO()
    saved.write(output, space_around_delimiters=False)
    atomic(JOURNAL, json.dumps({"candidate": identifier, "previous": previous}).encode())
    try:
        atomic(path, output.getvalue().encode())
        nm("connection", "load", str(path))
        nm("--wait", "20", "connection", "up", "uuid", identifier, "ifname", "wlan0", timeout=24)
        if active_wifi(require_address=True) != identifier:
            raise ValueError("Saved network did not supply an active IPv4 connection")
        nm("connection", "modify", "uuid", identifier,
           "connection.autoconnect", "yes", "connection.autoconnect-priority", "20")
        clear_journal()
    except BaseException:
        rollback()
        raise


def clear_journal():
    JOURNAL.unlink(missing_ok=True)
    descriptor = os.open(STATE, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def rollback(*, boot=False):
    if not JOURNAL.exists() and not JOURNAL.is_symlink():
        return
    journal = json.loads(read_file(JOURNAL, 0, private=True)[0])
    if set(journal) != {"candidate", "previous"}:
        raise ValueError("Invalid Wi-Fi recovery attempt")
    previous = journal["previous"]
    if previous is not None and not UUID.fullmatch(previous):
        raise ValueError("Invalid previous Wi-Fi connection")
    path = candidate_path(journal["candidate"])
    safe_parents(PROFILES, Path("/"), 0)
    if not boot:
        try:
            nm("connection", "delete", "uuid", journal["candidate"])
        except subprocess.SubprocessError:
            pass
    path.unlink(missing_ok=True)
    descriptor = os.open(PROFILES, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    if not boot and previous and active_wifi() != previous:
        nm("--wait", "12", "connection", "up", "uuid", previous, "ifname", "wlan0", timeout=16)
    clear_journal()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("capture", "restore", "cleanup", "boot"))
    action = parser.parse_args().action
    if os.geteuid() != 0:
        parser.error("Wi-Fi recovery requires the local root service")
    private_dir(STATE, 0)
    fd = os.open(STATE / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as lock:
        info = os.fstat(lock.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1):
            raise ValueError("Wi-Fi recovery lock is unsafe")
        fcntl.flock(lock, fcntl.LOCK_EX)
        if action in {"cleanup", "boot"}:
            rollback(boot=action == "boot")
            return
        report(action + "-running")
        try:
            (capture if action == "capture" else restore)()
        except (OSError, KeyError, TypeError, ValueError, configparser.Error, subprocess.SubprocessError):
            report(action + "-failed")
            raise SystemExit(1) from None
        report(action + "-done")


if __name__ == "__main__":
    main()
