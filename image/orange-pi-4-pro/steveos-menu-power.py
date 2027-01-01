"""Serve local FrameOS controls for display, Wi-Fi and shutdown."""
from contextlib import contextmanager
import fcntl
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
import subprocess
import sys
import hashlib
import json
import re
import runpy
import socket
import tempfile
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

sys.path.insert(0, "/usr/local/libexec/steve-display-management")
from display_control import atomic_json, load_json, make_request

CONTROL = Path("/run/steve-display-control/menu-sleep.json")
SCHEDULE = Path("/etc/steveos/display-schedule.json")


def request_sleep():
    schedule = load_json(SCHEDULE)
    if not schedule:
        raise ValueError("Display schedule configuration unavailable")
    request = make_request("asleep", schedule)
    atomic_json(CONTROL, request)
    try:
        subprocess.run(
            ["/usr/bin/systemctl", "start", "steve-display-schedule.service"],
            check=True, timeout=6, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        status = load_json(CONTROL.with_name("status.json"))
        if not status or status.get("requestId") != request["requestId"] or status.get("screenAwake") is not False:
            raise ValueError("Display did not acknowledge sleep")
    except (OSError, ValueError, subprocess.SubprocessError):
        if load_json(CONTROL) == request:
            CONTROL.unlink(missing_ok=True)
        raise


WIFI_DIR = Path("/run/steveos-wifi-picker")
DRAFT = WIFI_DIR / "draft.json"
PROFILES = Path("/etc/NetworkManager/system-connections")
SETUP_CONTROL = "/usr/local/libexec/steveos-first-run.py"
KEYBOARD_ACTIONS = {"setup-key", "wifi-setup-key", "settings-calendar-key", "settings-access-key", "settings-matter-key", "settings-volume-key", "settings-updates-key"}
KEYS = (
    ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"),
    ("!@#$%^&*()", "-_=+[]{}\\|", ";:'\",.<>/?", "`~"),
)


def command(*args, timeout=6):
    return subprocess.run(args, check=True, timeout=timeout, capture_output=True,
                          text=True, encoding="utf-8", errors="replace").stdout.strip()


def nm(*args, timeout=6):
    return command("/usr/bin/nmcli", *args, timeout=timeout)


def addresses():
    result = {}
    data = json.loads(command("/usr/bin/ip", "-j", "address", "show"))
    for entry in data:
        link = {"wlan0": "wifi", "end0": "ethernet"}.get(entry["ifname"])
        if link:
            result[link] = [item["local"] for item in entry.get("addr_info", [])
                            if item.get("scope") == "global"]
    return result


def scan():
    output = nm("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                "ifname", "wlan0", "--rescan", "yes", timeout=12)
    networks = {}
    for line in output.splitlines():
        fields = [re.sub(r"\\(.)", r"\1", part)
                  for part in re.findall(r"((?:\\.|[^:\\])*):", line + ":")]
        if len(fields) != 4:
            continue
        active, ssid, signal, security = fields
        if not ssid or not signal.isdecimal() or len(ssid.encode()) > 32 or not ssid.isprintable():
            continue
        mode = "open" if security in ("", "--") else (
            "personal" if "WPA2" in security.split() and "802.1X" not in security else "unsupported")
        row = {"ssid": ssid, "signal": int(signal), "mode": mode, "active": active == "*"}
        key = (ssid, mode)
        old = networks.get(key)
        if not old or (row["active"], row["signal"]) > (old["active"], old["signal"]):
            networks[key] = row
    return sorted(networks.values(), key=lambda row: (not row["active"], -row["signal"]))[:60]


def connect(network, password):
    ssid = network["ssid"].encode()
    secured = network["mode"] == "personal"
    if secured:
        if re.fullmatch(r"[a-fA-F0-9]{64}", password):
            psk = password
        elif 8 <= len(password.encode()) <= 63:
            psk = hashlib.pbkdf2_hmac("sha1", password.encode(), ssid, 4096, 32).hex()
        else:
            raise ValueError("Use 8–63 characters or a 64-digit hex key.")
    previous = nm("-g", "GENERAL.CON-UUID", "device", "show", "wlan0")
    identifier = str(uuid4())
    path = PROFILES / f"steveos-picker-{identifier}.nmconnection"
    raw_ssid = "".join(f"{byte};" for byte in ssid)
    profile = (f"[connection]\nid=SteveOS Wi-Fi {identifier[:8]}\nuuid={identifier}\n"
               "type=wifi\ninterface-name=wlan0\nautoconnect=false\n"
               f"[wifi]\nmode=infrastructure\nssid={raw_ssid}\ncloned-mac-address=permanent\n"
               "[ipv4]\nmethod=auto\nroute-metric=2048\n"
               "[ipv6]\nmethod=auto\nroute-metric=2048\n")
    if secured:
        profile += f"[wifi-security]\nkey-mgmt=wpa-psk\npsk={psk}\n"
    with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=PROFILES, prefix=".steveos-", delete=False) as temporary:
        temporary.write(profile)
        temp_path = Path(temporary.name)
    try:
        temp_path.replace(path)
        nm("connection", "load", str(path))
        nm("--wait", "16", "connection", "up", "uuid", identifier, "ifname", "wlan0", timeout=18)
        nm("connection", "modify", "uuid", identifier, "connection.autoconnect", "yes",
           "connection.autoconnect-priority", "10")
        if nm("-g", "GENERAL.CON-UUID", "device", "show", "wlan0") != identifier:
            raise ValueError("Wi-Fi did not stay connected. Try again.")
    except (OSError, ValueError, subprocess.SubprocessError):
        try:
            nm("--wait", "3", "connection", "delete", "uuid", identifier, timeout=4)
        except subprocess.SubprocessError:
            pass
        path.unlink(missing_ok=True)
        if re.fullmatch(r"[0-9a-f-]{36}", previous):
            try:
                nm("--wait", "0", "connection", "up", "uuid", previous, "ifname", "wlan0")
            except subprocess.SubprocessError:
                pass
        raise
    finally:
        temp_path.unlink(missing_ok=True)


RECOVERY_STATUS = Path("/run/caribou-wifi-recovery/status.json")
RECOVERY_BASELINE = Path("/var/lib/caribou-wifi-recovery/known-good.json")
RECOVERY_READY = Path("/etc/systemd/system/caribou-wifi-recovery@.service")
OWNER_READY = Path("/var/lib/steveos/owner-ready")
RECOVERY_ACTIONS = {"save-wifi", "restore-wifi", "confirm-wifi-restore", "cancel-wifi-restore"}


def wifi_recovery_status(state):
    request = state.get("recoveryRequest")
    if request not in ("capture", "restore"):
        return False, ""
    started = state.get("recoveryStarted", 0)
    try:
        outcome = load_json(RECOVERY_STATUS).get("state") if RECOVERY_STATUS.stat().st_mtime >= started else None
    except (OSError, AttributeError, ValueError):
        outcome = None
    messages = {
        "capture-done": "Current Wi-Fi saved for recovery.",
        "capture-failed": "Could not save Wi-Fi. Connect to a working network and try again.",
        "restore-done": "Saved Wi-Fi restored. Scan again to refresh the network list.",
        "restore-failed": "Could not restore saved Wi-Fi. Scan again to check the connection.",
    }
    if outcome in messages:
        return False, messages[outcome]
    if time.time() - started >= 90:
        return False, "Wi-Fi recovery did not finish in time. Scan again."
    return True, "Saving current Wi-Fi…" if request == "capture" else "Restoring saved Wi-Fi…"


def start_wifi_recovery(state, request):
    if not (RECOVERY_READY.is_file() and OWNER_READY.is_file()) or state.get("selected") is not None:
        raise ValueError("Wi-Fi recovery requires the local owner Wi-Fi menu")
    if request == "restore" and not RECOVERY_BASELINE.is_file():
        raise ValueError("Save a working Wi-Fi connection first")
    busy, _ = wifi_recovery_status(state)
    if busy:
        return
    started = time.time()
    command("/usr/bin/systemctl", "--no-block", "start", f"caribou-wifi-recovery@{request}.service")
    state.update(recoveryRequest=request, recoveryStarted=started, message="")


PORTAL_SERVICE = "steveos-portal.service"
PORTAL_INPUTS = tuple(Path(name) for name in (
    "/etc/systemd/system/" + PORTAL_SERVICE, "/etc/systemd/system/steveos-portal-browser.service",
    "/usr/bin/firefox-esr", "/etc/firefox/policies/policies.json", "/usr/share/firefox-esr/distribution/policies.json",
))
PORTAL_BUSY = tuple(Path(name) for name in (
    "/var/lib/steveos-first-run/pending", "/run/caribou-terminal/display-claimed",
    "/var/lib/caribou-restore/request", "/run/steveos-portal/display-claimed",
))


def guest_available(state):
    return (state.get("selected") is None and not state.get("confirmRecovery")
            and not state.get("joinStarted") and not wifi_recovery_status(state)[0]
            and any(row["active"] for row in state["networks"]) and OWNER_READY.is_file()
            and not any(path.exists() for path in PORTAL_BUSY)
            and all(path.is_file() for path in PORTAL_INPUTS))


def open_guest(state):
    if not guest_available(state):
        return "Connect to Wi-Fi and finish setup before signing in."
    try:
        if touch_upload("upload-status").get("state") not in ("idle", "stopped"):
            return "End Upload Wi-Fi before signing in."
        if not nm("-g", "GENERAL.STATE", "device", "show", "wlan0").startswith("100 "):
            return "Wi-Fi disconnected. Scan again."
        setup = runpy.run_path(SETUP_CONTROL)
        with setup["update_interlock"]() as allowed:
            if not allowed:
                return setup["UPDATE_BUSY"]
        # The service independently claims the display and interlocks with updates.
        command("/usr/bin/systemctl", "--no-block", "start", PORTAL_SERVICE)
        return "Opening Guest Sign-in…"
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return "Sign-in unavailable. Check Wi-Fi and try again."


def picker_layout(state):
    buttons = []
    def button(x, y, w, h, label, action):
        buttons.append((x, y, w, h, label, action))
    if state.get("confirmRecovery"):
        button(32, 700, 220, 66, "Cancel", "cancel-wifi-restore")
        button(918, 700, 330, 66, "Restore Saved Wi-Fi", "confirm-wifi-restore")
        return buttons
    if state.get("selected") is not None:
        button(32, 700, 260, 66, "Back to Networks", "back")
        button(1010, 700, 238, 66, "Join Wi-Fi", "join")
        if state["networks"][state["selected"]]["mode"] == "open":
            return buttons
        label = "Hide Password" if state.get("passwordVisible") else "Show Password"
        button(1010, 142, 238, 68, label, "toggle-password")
        button(802, 142, 190, 68, "Backspace", "backspace")
        keys = KEYS[int(state["symbols"])]
        for i, row in enumerate(keys):
            if state["shift"] and not state["symbols"]:
                row = row.upper()
            for j, key in enumerate(row):
                button(32 + 110 * j, 226 + 96 * i, 100, 78, key, key)
        button(310, 700, 146, 66, "ABC" if state["symbols"] else "Symbols", "symbols")
        button(474, 700, 160, 66, "Lowercase" if state["shift"] else "Uppercase", "shift")
        button(652, 700, 150, 66, "Space", " ")
    else:
        # The existing scene draws and routes these buttons for both touch and mouse.
        if guest_available(state):
            button(710, 25, 270, 64, "Guest Sign-in", "guest-sign-in")
        page = state["page"]
        for i, network in enumerate(state["networks"][page * 7:page * 7 + 7]):
            annotation = ("Connected" if network["active"] else
                          {"personal": "Password", "open": "Open", "unsupported": "Unsupported"}[network["mode"]])
            button(32, 124 + i * 79, 1216, 68,
                   f'{network["ssid"]}   ·   {annotation}   ·   {network["signal"]}%', page * 7 + i)
        if page:
            button(370, 700, 172, 66, "Previous", "previous")
        if (page + 1) * 7 < len(state["networks"]):
            button(558, 700, 120, 66, "Next", "next")
        if RECOVERY_READY.is_file() and OWNER_READY.is_file():
            if any(row["active"] for row in state["networks"]):
                button(32, 700, 322, 66, "Save Current Wi-Fi", "save-wifi")
            if RECOVERY_BASELINE.is_file():
                button(694, 700, 338, 66, "Restore Saved Wi-Fi", "restore-wifi")
        button(1048, 700, 200, 66, "Scan again", "scan")
    return buttons


def picker_payload(state):
    index = state["selected"]
    network = state["networks"][index] if index is not None else None
    flash = state.get("keyFlash")
    buttons = picker_layout(state)
    recovery_busy, recovery_message = wifi_recovery_status(state)
    return {
        "recoveryBusy": recovery_busy,
        "keyFlash": flash[:2] if flash and 0 <= time.time() - flash[2] < 0.15 else None,
        "joining": bool(state.get("joinStarted")),
        "network": network["ssid"] if network else None,
        "passwordLength": len(state["password"]),
        "passwordVisible": bool(network and state.get("passwordVisible")),
        "secured": bool(network and network["mode"] == "personal"),
        "message": recovery_message or state["message"],
        "buttons": [row[:5] for row in buttons],
        "keyboardFocus": next((row[:2] for row in buttons
                               if row[-1] == state.get("focusAction")), None),
    }


@contextmanager
def picker_lock():
    with (WIFI_DIR / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def picker_state():
    state = load_json(DRAFT)
    if state and 0 <= time.time() - state.get("updated", 0) < 120:
        if state.get("joinStarted") and time.time() - state["joinStarted"] >= 45:
            state.pop("joinStarted")
            state["message"] = "Wi-Fi connection timed out. Try again."
        return state
    DRAFT.unlink(missing_ok=True)
    return {"networks": [], "page": 0, "selected": None, "password": "",
            "passwordVisible": False, "symbols": False, "shift": False,
            "message": "Tap Scan again to find Wi-Fi networks."}


def save_picker(state):
    state["updated"] = time.time()
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=WIFI_DIR, delete=False) as file:
        json.dump(state, file)
    Path(file.name).replace(DRAFT)


def picker_scan():
    state = picker_state()
    for key in ("focusAction", "confirmRecovery", "recoveryRequest", "recoveryStarted"):
        state.pop(key, None)
    state.update(page=0, selected=None, password="", passwordVisible=False, networks=[], message="")
    try:
        state["networks"] = scan()
        if not state["networks"]:
            state["message"] = "No networks found."
    except (OSError, subprocess.SubprocessError):
        state["message"] = "Wi-Fi scan failed. Try again."
    save_picker(state)
    return state


def picker_tap(x, y):
    state = picker_state()
    if state.get("joinStarted") or wifi_recovery_status(state)[0]:
        return state, None
    pressed = next((item for item in picker_layout(state)
                    if item[0] <= x < item[0] + item[2] and item[1] <= y < item[1] + item[3]), None)
    if pressed is None:
        return state, None
    state.pop("focusAction", None)
    action = pressed[-1]
    if isinstance(action, str) and (len(action) == 1 or action in {"shift", "symbols", "backspace", "toggle-password"}):
        state["keyFlash"] = [*pressed[:2], time.time()]
    return picker_action(state, action)


def picker_action(state, action):
    if action == "scan":
        return picker_scan(), None
    if action == "guest-sign-in":
        state["message"] = open_guest(state)
    elif action == "save-wifi":
        start_wifi_recovery(state, "capture")
    elif action == "restore-wifi":
        state.pop("recoveryRequest", None)
        state.update(confirmRecovery=True, message="Restore the saved Wi-Fi? The frame may disconnect briefly.")
    elif action == "confirm-wifi-restore":
        if state.pop("confirmRecovery", False):
            start_wifi_recovery(state, "restore")
    elif action == "cancel-wifi-restore":
        state.pop("confirmRecovery", None)
        state["message"] = ""
    elif action == "back":
        state.update(selected=None, password="", passwordVisible=False, message="")
    elif action in ("next", "previous"):
        state["page"] += 1 if action == "next" else -1
    elif isinstance(action, int):
        network = state["networks"][action]
        if network["active"]:
            state["message"] = "Already connected."
        elif network["mode"] == "unsupported":
            state["message"] = "Choose an open or WPA2 Personal network."
        else:
            state.update(selected=action, password="", passwordVisible=False, message="", symbols=False, shift=False)
    elif action == "toggle-password":
        state["passwordVisible"] = not state.get("passwordVisible", False)
    elif action in ("symbols", "shift"):
        state[action] = not state[action]
    elif action == "backspace":
        state["password"] = state["password"][:-1]
    elif action == "join":
        network = state["networks"][state["selected"]]
        password = state["password"]
        started = time.time()
        state.update(password="", passwordVisible=False, joinStarted=started, message="")
        save_picker(state)
        return state, (started, network, password)
    elif len(state["password"]) < 64:
        state["password"] += action
    save_picker(state)
    return state, None


def picker_keyboard(state, keyboard, choose):
    if state.get("joinStarted") or wifi_recovery_status(state)[0]:
        return state, None, False
    state.pop("keyFlash", None)
    selected = state["selected"]
    secured = selected is not None and state["networks"][selected]["mode"] == "personal"
    rows = [row for row in picker_layout(state)
            if isinstance(row[-1], int) or row[-1] in {"back", "join", "toggle-password", "previous", "next", "scan"} | RECOVERY_ACTIONS]
    rows.sort(key=lambda row: (row[1], row[0]))
    key = keyboard.get("key")
    if secured and ("text" in keyboard or key in {"Backspace", "Clear"}):
        state.pop("focusAction", None)
        if key == "Clear":
            state["password"] = ""
        elif key == "Backspace":
            state["password"] = state["password"][:-1]
        else:
            state["password"] = (state["password"] + keyboard["text"])[:64]
        save_picker(state)
        return state, None, False
    action = choose(state, rows, keyboard, "join" if selected is not None else rows[0][-1],
                    escape="back" if selected is not None else
                    "cancel-wifi-restore" if state.get("confirmRecovery") else "exit")
    if action == "exit":
        return state, None, True
    if action is not None:
        if action != "toggle-password":
            state.pop("focusAction", None)
        state, join = picker_action(state, action)
        return state, join, False
    save_picker(state)
    return state, None, False


def finish_join(started, network, password):
    message = ""
    try:
        connect(network, password)
    except ValueError as error:
        message = str(error)
    except (OSError, subprocess.SubprocessError):
        message = "Could not join. Check the password and try again."
    with picker_lock():
        state = picker_state()
        if state.get("joinStarted") != started:
            return False
        state.pop("joinStarted")
        if message:
            state["message"] = message
        else:
            for row in state["networks"]:
                row["active"] = row == network
            state.update(selected=None, message="Connected to " + network["ssid"])
        save_picker(state)
    return not message

PAIRING = WIFI_DIR / "pairing.json"


def touch_pairing(action):
    invocation = ["/usr/bin/setpriv", "--reuid=admin", "--regid=admin", "--clear-groups",
                  "/usr/local/bin/steveos-ssmp", "touch-pairing"]
    with picker_lock():
        data = load_json(PAIRING)
        if action == "pair-open" and (not data or data["expires"] <= time.time()):
            if not Path("/run/systemd/timesync/synchronized").is_file():
                raise ValueError("Clock is not synchronized")
            data = json.loads(command(*invocation, "open"))
            atomic_json(PAIRING, data)
        if action == "pair-cancel":
            if data:
                subprocess.run(invocation + ["cancel"], input=data["token"] + "\n", text=True,
                               check=True, timeout=6, capture_output=True)
                PAIRING.unlink(missing_ok=True)
            return {}
        if not data or data["expires"] <= time.time():
            return {}
        return {"expires": data["expires"], "matrix": data["matrix"]}


def touch_upload(action):
    client = runpy.run_path("/usr/local/libexec/steve-upload-wifi/client.py")
    state = client["request"](action.removeprefix("upload-"))
    password = state.pop("password", None)
    if password:
        process = subprocess.run(
            ["/usr/bin/setpriv", "--reuid=admin", "--regid=admin", "--clear-groups",
             "/usr/local/bin/steveos-ssmp", "touch-upload-qr"],
            input=password + "\n", text=True, check=True, timeout=6, capture_output=True)
        state["matrix"] = json.loads(process.stdout)
    return state


def display_allows_forecast():
    """Read the local scheduler's decision. Never request a wake or override."""
    status = load_json(CONTROL.with_name("status.json"))
    if not status or status.get("applied") is not True or status.get("error") is not None:
        return False
    if status.get("screenAwake") is True:
        return True
    # The scheduler reports null in automatic mode when scheduling is disabled.
    return (status.get("mode") == "auto" and "screenAwake" in status and status["screenAwake"] is None
            and (load_json(SCHEDULE) or {}).get("enabled") is False)


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, data=None):
        body = json.dumps(data).encode() if data is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)
        self.wfile.flush()

    def do_GET(self):
        if self.path == "/updates-status":
            if (self.headers.get("Host") != "127.0.0.1:8788" or self.headers.get("X-SteveOS-Action") != "updates-status"
                    or any(key in self.headers for key in ("Origin", "Sec-Fetch-Site", "X-Forwarded-For"))):
                self.reply(403)
                return
            setup = runpy.run_path(SETUP_CONTROL)
            info = {} if setup["PENDING"].is_file() else setup["update_status"]()
            self.reply(200, {"attention": info.get("attention") is True,
                             "rebootRequired": info.get("rebootRequired") is True})
        elif self.path == "/display-status":
            self.reply(200, {"allowForecast": display_allows_forecast()})
        elif self.path == "/status":
            try:
                status = addresses()
                device = load_json(Path("/var/lib/steveos-first-run/device.json"))
                if isinstance(device, dict) and isinstance(device.get("name"), str):
                    status["deviceName"] = device["name"][:40]
                self.reply(200, status)
            except (OSError, ValueError, subprocess.SubprocessError):
                self.reply(503)
        elif self.path == "/wifi":
            with picker_lock():
                state = picker_state()
                response = picker_payload(state)
                if (response["secured"] and state.get("passwordVisible") is True
                        and self.headers.get("Host") == "127.0.0.1:8788"
                        and self.headers.get("X-SteveOS-Action") == "wifi-view"
                        and "Origin" not in self.headers and "Sec-Fetch-Site" not in self.headers):
                    response["password"] = state["password"]
            self.reply(200, response)
        else:
            self.reply(404)

    def keyboard_input(self, keys):
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not 0 < len(lengths[0]) <= 3 or not re.fullmatch(r"[0-9]+", lengths[0]):
            raise ValueError("Invalid keyboard input length")
        size = int(lengths[0])
        if not 0 < size <= 256 or self.headers.get_content_type() != "application/json":
            raise ValueError("Invalid keyboard input body")
        body = self.rfile.read(size)
        if len(body) != size:
            raise ValueError("Incomplete keyboard input body")
        keyboard = json.loads(body)
        if isinstance(keyboard, dict):
            if (set(keyboard) == {"text"} and isinstance(keyboard["text"], str)
                    and 0 < len(keyboard["text"]) <= 16 and keyboard["text"].isprintable()):
                return keyboard
            if (set(keyboard) == {"key", "shift"} and isinstance(keyboard["key"], str)
                    and keyboard["key"] in keys and isinstance(keyboard["shift"], bool)):
                return keyboard
        raise ValueError("Invalid keyboard input")

    def do_POST(self):
        route = urlsplit(self.path)
        action = route.path[1:]
        if (action not in {"voice-calendar-ready", "voice-cowbell", "screen-off", "shutdown", "reboot", "wifi-scan", "wifi-tap", "wifi-exit", "pair-open", "pair-status", "pair-cancel", "upload-start", "upload-status", "upload-stop", "setup-status", "setup-tap", "settings-open", "settings-open-csmp", "settings-open-calendar", "settings-open-access", "settings-access-view", "settings-open-status",
                           "settings-open-updates", "settings-updates-status", "settings-updates-tap", "settings-status", "settings-tap", "settings-media", "settings-time-zone"} | KEYBOARD_ACTIONS
                or self.headers.get("X-SteveOS-Action") != action or self.headers.get("Origin")
                or ((action in {"reboot", "voice-calendar-ready", "voice-cowbell"} or action.startswith(("pair-", "upload-"))) and
                    (self.headers.get("Host") != "127.0.0.1:8788" or self.headers.get("Sec-Fetch-Site") or route.query))
                or (action.startswith(("setup-", "settings-", "wifi-")) and
                    (self.headers.get("Host") != "127.0.0.1:8788" or self.headers.get("Sec-Fetch-Site")))
                or ((action in KEYBOARD_ACTIONS or action == "settings-access-view") and (route.query or "Origin" in self.headers
                    or "Sec-Fetch-Site" in self.headers or self.headers.get("Host") != "127.0.0.1:8788"))
                or (action.startswith(("settings-open-updates", "settings-updates-")) and
                    any(key in self.headers for key in ("Origin", "Sec-Fetch-Site", "X-Forwarded-For")))
                or "Transfer-Encoding" in self.headers
                or (action not in KEYBOARD_ACTIONS and self.headers.get("Content-Length", "0") != "0")):
            self.reply(403)
            return
        response = None
        join = None
        resume = False
        scene = None
        try:
            setup = runpy.run_path(SETUP_CONTROL) if action in KEYBOARD_ACTIONS else None
            keyboard = None
            if setup:
                try:
                    keyboard = self.keyboard_input(setup["KEYBOARD_KEYS"])
                except ValueError:
                    self.reply(400)
                    return
            if action == "wifi-setup-key":
                with picker_lock():
                    draft = setup["read"](setup["DRAFT"], setup["initial"]())
                    if not setup["PENDING"].is_file() or draft["step"] != "wifi":
                        self.reply(409)
                        return
                    state, join, exit_to_setup = picker_keyboard(picker_state(), keyboard, setup["keyboard_choice"])
                    if exit_to_setup:
                        DRAFT.unlink(missing_ok=True)
                        scene = setup["SETUP_SCENE"]
                    response = picker_payload(state)
            elif action == "settings-time-zone":
                setup = runpy.run_path(SETUP_CONTROL)
                supplied = self.headers.get("X-Caribou-Frame-Key", "")
                if not setup["FRAME_TIME_ZONE"].is_file() or not supplied or len(supplied) > 128:
                    self.reply(403)
                    return
                key = setup["read"](setup["FRAME"], {})["frameAccessKey"]
                if not isinstance(key, str) or not compare_digest(supplied.encode(), key.encode()):
                    self.reply(403)
                    return
                query = parse_qs(route.query, strict_parsing=True, max_num_fields=1)
                if set(query) != {"zone"} or len(query["zone"]) != 1:
                    raise ValueError("Invalid timezone request")
                # The CSMP API serializes writes alongside other schedule edits.
                # A native settings request already holds the touch picker lock.
                setup["save_timezone"](query["zone"][0])
                self.reply(204)
                return
            elif action.startswith(("setup-", "settings-")):
                coordinates = None
                if action in {"setup-tap", "settings-tap", "settings-updates-tap"}:
                    query = parse_qs(route.query, strict_parsing=True, max_num_fields=2)
                    if set(query) != {"x", "y"} or any(len(values) != 1 for values in query.values()):
                        raise ValueError("Invalid setup coordinates")
                    coordinates = (int(query["x"][0]), int(query["y"][0]))
                    if not (0 <= coordinates[0] < 1280 and 0 <= coordinates[1] < 800):
                        raise ValueError("Invalid setup coordinates")
                elif route.query:
                    raise ValueError("Unexpected setup query")
                setup = setup or runpy.run_path(SETUP_CONTROL)
                with picker_lock():
                    if action in {"settings-calendar-key", "settings-access-key", "settings-matter-key", "settings-volume-key", "settings-updates-key"}:
                        response = setup["settings_request"](action, keyboard=keyboard)
                    elif keyboard is not None:
                        response = setup["request"](action, keyboard=keyboard)
                    else:
                        response = setup["settings_request" if action.startswith("settings-") else "request"](action, coordinates)
                scene = response.pop("_scene", None)
                self.reply(200, response)
                if scene:
                    try:
                        setup["dispatch"](scene)
                    except (OSError, ValueError, KeyError, RuntimeError):
                        pass
                return
            elif action.startswith("pair-"):
                self.reply(200, touch_pairing(action))
                return
            elif action.startswith("upload-"):
                with picker_lock():
                    if action == "upload-start" and wifi_recovery_status(picker_state())[0]:
                        self.reply(409)
                        return
                    self.reply(200, touch_upload(action))
                return
            elif action == "voice-calendar-ready":
                with picker_lock():
                    if json.loads(Path("/run/steveos-wifi-picker/settings.json").read_bytes()).get("step") != "calendar":
                        self.reply(409)
                        return
                self.reply(204)
                return
            elif action == "voice-cowbell":
                if not Path("/var/lib/caribou-matter/allow-cowbell").is_file():
                    self.reply(403)
                    return
                command("/usr/bin/systemctl", "--no-block", "start", "caribou-cowbell@quote.service")
            elif action == "screen-off":
                request_sleep()
            elif action in {"shutdown", "reboot"}:
                setup = runpy.run_path(SETUP_CONTROL)
                with setup["update_interlock"]() as allowed:
                    if not allowed:
                        self.reply(409, {"error": setup["UPDATE_BUSY"]})
                        return
                    command("/usr/bin/systemctl", "--no-block", "poweroff" if action == "shutdown" else "reboot")
            else:
                with picker_lock():
                    if action == "wifi-scan":
                        state = picker_state()
                        if not state.get("joinStarted") and not wifi_recovery_status(state)[0]:
                            picker_scan()
                    elif action == "wifi-exit":
                        if not picker_state().get("joinStarted"):
                            DRAFT.unlink(missing_ok=True)
                    else:
                        query = parse_qs(route.query, strict_parsing=True, max_num_fields=3)
                        resume = query.get("resume") == ["1"]
                        x, y = (int(query[key][0]) for key in ("x", "y"))
                        if not (0 <= x < 1280 and 0 <= y < 800):
                            raise ValueError("Coordinates out of bounds")
                        state, join = picker_tap(x, y)
                        response = picker_payload(state)
        except (KeyError, OSError, ValueError, subprocess.SubprocessError):
            self.reply(503)
            return
        try:
            self.reply(204 if response is None else 200, response)
            if join:
                self.connection.shutdown(socket.SHUT_WR)
        finally:
            if join and finish_join(*join) and resume:
                setup = runpy.run_path(SETUP_CONTROL)
                scene = setup["SLIDESHOW"]
            if scene:
                try:
                    setup["dispatch"](scene, attempts=3)
                except (OSError, ValueError, KeyError, RuntimeError):
                    pass

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    with socket.socket(fileno=0) as connection:
        connection.settimeout(8)
        Handler(connection, connection.getpeername(), None)
