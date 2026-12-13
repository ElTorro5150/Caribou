"""Socket-activated root bridge; only sonic and three confirmed actions."""
import importlib.util
import json
import os
import socket
import struct
import subprocess

CONFIRMATIONS = {"restart-frameos": "Restart", "restart-uploader": "Restart Uploader", "reboot": "Reboot", "shutdown": "Shut Down"}


def handle(connection, expected_uid, perform):
    connection.settimeout(25)
    try:
        _, uid, _ = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != expected_uid:
            raise ValueError("unauthorized_peer")
        data = bytearray()
        while b"\n" not in data:
            chunk = connection.recv(min(1024, 4097-len(data)))
            if not chunk:
                raise ValueError("incomplete_request")
            data.extend(chunk)
            if len(data) > 4096:
                raise ValueError("oversized_request")
        request = json.loads(data)
        if request == {"probe": True}:
            connection.sendall(b'{"ok":true,"probe":true}\n')
            return
        if not isinstance(request, dict) or set(request) != {"action", "confirmation"}:
            raise ValueError("invalid_request")
        action = request["action"]
        if not isinstance(action, str) or action not in CONFIRMATIONS or request["confirmation"] != CONFIRMATIONS[action]:
            raise ValueError("confirmation_required")
        result = perform(action)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
        result = {"ok": False, "error": "system_action_failed"}
    connection.sendall(json.dumps(result).encode("utf-8")+b"\n")


def main():
    if os.geteuid() != 0:
        raise PermissionError("root_required")
    import pwd
    spec = importlib.util.spec_from_file_location("root_system_control", "/usr/local/libexec/steve-system-control.py")
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    with socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        handle(connection, pwd.getpwnam("sonic").pw_uid, helper.perform)


if __name__ == "__main__":
    main()
