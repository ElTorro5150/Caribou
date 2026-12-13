"""Authenticated callers may request only the installed helper's fixed actions."""
import hashlib
import json
from pathlib import Path
import socket

HELPER = Path("/usr/local/libexec/steve-system-control.py")
MARKER = Path("/etc/steve-system-control.json")
HELPER_SHA256 = "927684f7fad24d4e0751ae788ed4b017a0a6ab3f821ed1f1b76e2bb335b471e8"
BROKER = Path("/usr/local/libexec/steve-system-broker.py")
SOCKET = Path("/run/steve-system-control.sock")
BROKER_SHA256 = "99e5516264d2f29faf7892c882848b09a76b4ab0b4766b0c4d952326b51f26bd"
LEGACY_HELPER_SHA256 = "cb9d85cb027d4a133fb31860b2c0d8757e6ac166f7fd07521b070daaadbb3521"
LEGACY_BROKER_SHA256 = "509d8e657d758ae04b6796e961fd456be5a04f6f069ee3f24c69c8786bf49197"
LEGACY_ACTIONS = ("restart-frameos", "reboot", "shutdown")
CONFIRMATIONS = {"restart-frameos": "Restart", "restart-uploader": "Restart Uploader", "reboot": "Reboot", "shutdown": "Shut Down"}


def trusted_file(path):
    try:
        info = path.stat()
        parent = path.parent.stat()
        return (path.is_file() and not path.is_symlink() and info.st_uid == 0 and not info.st_mode & 0o022
                and not path.parent.is_symlink() and parent.st_uid == 0 and not parent.st_mode & 0o022)
    except OSError:
        return False


def capabilities():
    ready = False
    try:
        if trusted_file(HELPER) and trusted_file(MARKER) and trusted_file(BROKER):
            marker = json.loads(MARKER.read_text(encoding="utf-8"))
            version = marker.get("version")
            expected_helper = HELPER_SHA256 if version == 3 else LEGACY_HELPER_SHA256
            expected_broker = BROKER_SHA256 if version == 3 else LEGACY_BROKER_SHA256
            ready = (type(version) is int and version in (2, 3) and marker.get("transport") == "unix-socket" and marker.get("helperSha256") == expected_helper
                     and hashlib.sha256(HELPER.read_bytes()).hexdigest() == expected_helper
                     and marker.get("brokerSha256") == expected_broker
                     and hashlib.sha256(BROKER.read_bytes()).hexdigest() == expected_broker
                     and SOCKET.is_socket() and SOCKET.stat().st_uid == 0)
    except (OSError, ValueError, AttributeError):
        pass
    ready = ready and probe()
    return {"ready": ready, "actions": list(CONFIRMATIONS if version == 3 else LEGACY_ACTIONS) if ready else []}


def exchange(payload):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(25)
        connection.connect(str(SOCKET))
        connection.sendall(json.dumps(payload).encode("utf-8") + b"\n")
        data = bytearray()
        while b"\n" not in data:
            chunk = connection.recv(min(1024, 4097-len(data)))
            if not chunk:
                raise ValueError("incomplete_response")
            data.extend(chunk)
            if len(data) > 4096:
                raise ValueError("oversized_response")
    return json.loads(data)


def probe():
    try:
        result = exchange({"probe": True})
        return result.get("ok") is True and result.get("probe") is True
    except (OSError, ValueError, AttributeError):
        return False


def request_action(action):
    if not isinstance(action, str) or action not in CONFIRMATIONS:
        raise ValueError("invalid_action")
    try:
        payload = exchange({"action": action, "confirmation": CONFIRMATIONS[action]})
        if payload.get("ok") is True and payload.get("action") == action:
            return {"ok": True, "action": action, "result": "completed" if action == "restart-frameos" else "requested"}
        if payload.get("error") == "cooldown":
            return {"ok": False, "error": "cooldown", "retryAfter": 60}
    except (OSError, ValueError, AttributeError):
        pass
    return {"ok": False, "error": "system_action_failed"}
