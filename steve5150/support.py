"""Bounded, read-only support summaries. Never export raw command output or logs."""
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.request


def command(args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=3)
        return result.stdout if result.returncode == 0 and len(result.stdout) <= 262144 else None
    except (OSError, subprocess.SubprocessError):
        return None


def remote_status():
    installed = shutil.which("tailscale") is not None
    summary = {"installed": installed, "connected": False, "state": "not-installed" if not installed else "unavailable",
               "deviceName": socket.gethostname()[:63], "addresses": [], "lastSeen": None}
    if not installed:
        return summary
    try:
        data = json.loads(command(["tailscale", "status", "--json"]) or "null")
        if not isinstance(data, dict):
            return summary
        state = data.get("BackendState")
        summary["state"] = {"Running": "connected", "Stopped": "disconnected", "NeedsLogin": "sign-in-required",
                            "NeedsMachineAuth": "approval-required", "Starting": "starting"}.get(state, "unavailable")
        summary["connected"] = state == "Running"
        own = data.get("Self") or {}
        name = own.get("HostName")
        if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,63}", name):
            summary["deviceName"] = name
        for value in (data.get("TailscaleIPs") or [])[:8]:
            address = ipaddress.ip_address(value)
            if address in ipaddress.ip_network("100.64.0.0/10") or address in ipaddress.ip_network("fd7a:115c:a1e0::/48"):
                summary["addresses"].append(str(address))
        # Do not return AuthURL, peer details, tailnet identity, keys or raw errors.
        seen = own.get("LastSeen")
        if isinstance(seen, str) and len(seen) <= 40:
            stamp = datetime.fromisoformat(seen.replace("Z", "+00:00"))
            if stamp.year > 2000 and stamp.tzinfo is not None:
                summary["lastSeen"] = stamp.isoformat()
    except (ValueError, TypeError, AttributeError):
        summary["state"] = "unavailable"
    return summary


def internet_status():
    # A fixed endpoint, no credentials/cookies, no response content is retained.
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("https://connectivitycheck.gstatic.com/generate_204", timeout=2) as response:
            return "online" if response.status == 204 and response.url == "https://connectivitycheck.gstatic.com/generate_204" else "portal-or-limited"
    except (OSError, ValueError):
        return "unavailable"


def frameos_build():
    frame = os.environ.get("STEVE5150_FRAMEOS_FRAME_JSON")
    if frame:
        try:
            with Path(frame).with_name("BUILD.json").open(encoding="utf-8") as stream:
                raw = stream.read(65537)
            if len(raw) <= 65536:
                manifest = json.loads(raw)
                version = manifest.get("frameosVersion") if isinstance(manifest, dict) else None
                if isinstance(version, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,100}", version):
                    return version
        except (OSError, ValueError):
            pass
    try:
        name = Path("/srv/frameos/current").resolve(strict=True).name
        if re.fullmatch(r"[A-Za-z0-9._-]{1,100}", name):
            return name
    except OSError:
        pass
    return "unavailable"


def _nm_signal():
    """Read the active station only. Never request a scan or collect SSIDs."""
    try:
        from gi.repository import Gio, GLib
    except ImportError:
        return _nmcli_signal()

    nm = "org.freedesktop.NetworkManager"
    wireless = nm + ".Device.Wireless"

    def call(path, interface, method, args):
        return bus.call_sync(nm, path, interface, method, args, None,
                             Gio.DBusCallFlags.NO_AUTO_START, 100, None).unpack()[0]

    def read(path, interface, key):
        return call(path, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (interface, key)))

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        device = call("/org/freedesktop/NetworkManager", nm, "GetDeviceByIpIface",
                      GLib.Variant("(s)", ("wlan0",)))
        # Only an activated infrastructure connection has a router signal.
        # In particular, Direct Upload uses the radio as an access point.
        if read(device, nm + ".Device", "State") != 100 or read(device, wireless, "Mode") != 2:
            return False, None
        active = read(device, wireless, "ActiveAccessPoint")
        if not active or active == "/":
            return True, None
        strength = read(active, nm + ".AccessPoint", "Strength")
        return True, strength if type(strength) is int and 0 <= strength <= 100 else None
    except GLib.Error:
        # An AP can disappear between calls. Retry on the next sample.
        return None, None


def _nmcli_signal():
    """Compatibility path for images without GObject introspection."""
    try:
        result = subprocess.run(
            ["/usr/bin/nmcli", "-t", "-f", "IN-USE,SIGNAL", "device", "wifi", "list",
             "ifname", "wlan0", "--rescan", "no"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"},
            timeout=0.5, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None, None
    for line in result.stdout.splitlines():
        if line.startswith(b"*:"):
            value = line[2:]
            if re.fullmatch(rb"[0-9]{1,3}", value) and int(value) <= 100:
                return True, int(value)
            return True, None
    return False, None


class WifiStrength:
    """Share the current reading between frame views and both Gunicorn threads."""

    def __init__(self):
        self._lock = threading.Lock()
        self._expires = 0.0
        self._sample = (None, None)

    def __call__(self):
        with self._lock:
            now = time.monotonic()
            if now >= self._expires:
                self._sample = _nm_signal()
                self._expires = now + 5.0
            connected, percent = self._sample
            return {"connected": connected, "percent": percent}


wifi_strength = WifiStrength()


def diagnostics():
    services = {}
    slideshow_unit = os.environ.get("STEVE5150_FRAMEOS_UNIT") or "frameos.service"
    for label, unit in (("slideshow", slideshow_unit), ("uploader", "steve5150-app.service"), ("web", "steve5150-caddy.service")):
        raw = command(["systemctl", "show", unit, "--property=ActiveState", "--value"])
        value = (raw or "").strip()
        services[label] = value if value in {"active", "inactive", "failed", "activating", "deactivating"} else "unavailable"
    wifi = "unavailable"
    signal = None
    try:
        rows = Path("/proc/net/wireless").read_text().splitlines()[2:]
        if rows:
            fields = rows[0].split(":", 1)[1].split()
            level = float(fields[2].rstrip("."))
            wifi = "connected" if -130 <= level <= -1 else "available"
            signal = int(level) if -130 <= level <= -1 else None
    except (OSError, ValueError, IndexError):
        pass
    percent = None
    states = command(["nmcli", "--wait", "2", "-t", "-f", "TYPE,STATE", "device"])
    if states:
        wifi_states = [line.split(":", 1)[1] for line in states.splitlines() if line.startswith("wifi:")]
        if any(state in {"connected", "connected (externally)"} for state in wifi_states):
            wifi = "connected"
            signals = command(["nmcli", "--wait", "2", "-t", "-f", "IN-USE,SIGNAL", "device", "wifi", "list", "--rescan", "no"])
            for line in (signals or "").splitlines():
                if re.fullmatch(r"\*:\d{1,3}", line):
                    value = int(line.split(":")[1])
                    if 0 <= value <= 100:
                        percent = value
                        break
        elif wifi_states and signal is None:
            wifi = "disconnected"
    try:
        uptime = int(float(Path("/proc/uptime").read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        uptime = None
    return {"checkedAt": datetime.now(timezone.utc).isoformat(), "internet": internet_status(),
            "wifi": {"state": wifi, "signalDbm": signal, "signalPercent": percent}, "services": services,
            "build": frameos_build(), "uptimeSeconds": uptime}


def bundle_snapshot(payload):
    """Portable diagnostic snapshot, deliberately excluding identity and configuration files."""
    # This schema is independent of live status. Adding UI fields cannot silently
    # add them to a downloaded bundle. No peer names/IPs or raw logs are included.
    d = payload["diagnostics"]
    remote = payload["remoteSupport"]
    return {"format": "frameos-support-v1", "checkedAt": d["checkedAt"], "internet": d["internet"],
            "wifi": {k: d["wifi"].get(k) for k in ("state", "signalDbm", "signalPercent")},
            "services": {k: d["services"].get(k) for k in ("slideshow", "uploader", "web")},
            "build": d["build"], "uptimeSeconds": d["uptimeSeconds"],
            "lastWeatherUpdateAt": d.get("lastWeatherUpdateAt"),
            "remoteSupport": {k: remote[k] for k in ("installed", "connected", "state")}}


def last_weather_update(cache_path):
    """Return only a validated fetch timestamp, never cached location or weather data."""
    try:
        with Path(cache_path).open("r", encoding="utf-8") as source:
            raw = source.read(65537)
        if len(raw) > 65536:
            return None
        cache = json.loads(raw)
        value = cache.get("fetchedAt") if isinstance(cache, dict) else None
        if not isinstance(value, str) or len(value) > 40:
            return None
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None or stamp.year < 2000 or stamp > datetime.now(timezone.utc):
            return None
        return stamp.astimezone(timezone.utc).isoformat()
    except (OSError, ValueError, TypeError):
        return None
