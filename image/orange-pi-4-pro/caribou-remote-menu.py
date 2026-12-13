"""Frame controls for the settings panel's Tailscale upload workflow."""

from base64 import b64decode
import re
from textwrap import wrap
import time


REMOTE = "/api/remote-access"
INVITE = REMOTE + "/invite"
PNG_PREFIX = "data:image/png;base64,"
CONFIRMATIONS = {
    "begin-login": ("Sign in", "Start signing this frame in to Tailscale?"),
    "cancel-login": ("Cancel", "Cancel the pending Tailscale sign-in?"),
    "confirm-account": ("Connect", "Approve this Tailscale account for the frame?"),
    "enable-web": ("Enable", "Allow photo uploads from your Tailscale network?"),
    "disable-web": ("Pause", "Pause remote uploads? The frame will stay signed in."),
    "sign-out": ("Sign out", "Sign out of Tailscale? Remote uploads will stop."),
    "invite": ("Pair", "Create a one-time phone invitation that expires in five minutes?"),
}
STATUS_MESSAGES = {
    "unavailable": "Remote access needs the administrator update.",
    "needs-sign-in": "Sign in to your Tailscale account.",
    "signing-in": "Scan the private sign-in code, then refresh.",
    "disconnected": "Tailscale is disconnected. Check the frame's Internet connection.",
    "confirm-account": "Check the account above, then confirm it.",
    "https-setup-required": "Enable HTTPS certificates in your Tailscale account, then refresh.",
    "paused": "Remote uploads are paused.",
    "connected": "Remote uploads are ready. Connect your phone to Tailscale.",
    "device-approval-required": "Approve this frame in the Tailscale admin console, then refresh.",
    "pause-pending": "Pausing has not finished. Try Pause Remote Uploads again.",
    "web-unavailable": "The uploader is unavailable. Try Enable Remote Uploads.",
}
STATUS_FAILURE = "Remote access status is unavailable. Try Refresh."


def qr_image(value):
    if not isinstance(value, str) or not value.startswith(PNG_PREFIX) or len(value) > 32768:
        return None
    try:
        image = b64decode(value.removeprefix(PNG_PREFIX), validate=True)
    except ValueError:
        return None
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        return value
    return None


def actions(state):
    if not state.get("owner") or not state["status"].get("installed"):
        return set()
    status = state["status"]
    phase = status["state"]
    allowed = {"disable-web", "sign-out"}
    if phase == "signing-in":
        allowed.add("cancel-login")
    elif not status["connected"] and phase != "device-approval-required":
        allowed.add("begin-login")
    if status["canConfirm"] and status["nodeId"] and status["accountLabel"]:
        allowed.add("confirm-account")
    if status["canEnable"]:
        allowed.add("enable-web")
    if status["webEnabled"]:
        allowed.add("invite")
    return allowed


def refresh(state, api):
    try:
        response = api(REMOTE)
        if not isinstance(response, dict) or not isinstance(response.get("remoteAccess"), dict):
            raise ValueError("Invalid remote access status")
        remote = response["remoteAccess"]
        phase = remote["state"]
        if phase not in STATUS_MESSAGES:
            raise ValueError("Unknown remote access status")
        owner = response.get("localOwner") is True
        status = {key: remote.get(key) is True for key in ("installed", "connected", "canConfirm", "canEnable")}
        status.update(state=phase, webEnabled=remote.get("webEnabled") is True and phase == "connected",
                      nodeId=None, accountLabel=None, tailnet=None, qr=None)
        if owner:
            ident = remote.get("nodeId")
            label = remote.get("accountLabel")
            tailnet = remote.get("url")
            if isinstance(ident, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", ident):
                status["nodeId"] = ident
            if isinstance(label, str) and label and label.isprintable():
                status["accountLabel"] = label[:200]
            if isinstance(tailnet, str) and len(tailnet) <= 260:
                status["tailnet"] = tailnet
            if phase == "signing-in":
                status["qr"] = qr_image(remote.get("loginQr"))
            elif status["webEnabled"]:
                status["qr"] = qr_image(remote.get("accessQr"))
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        state.update(owner=False, status={}, message=STATUS_FAILURE)
        return False
    state.update(owner=owner, status=status)
    state.pop("message", None)
    return True


def initial(section, api):
    if section != "remote":
        raise ValueError("Unknown remote settings page")
    state = {"step": section}
    refresh(state, api)
    return state


def view(state):
    status = state["status"]
    phase = status.get("state", "unavailable")
    buttons = []
    lines = []
    title = "Remote Photo Access"
    description = "Use Tailscale to upload photos away from your frame."
    message = state.get("message") or STATUS_MESSAGES[phase]
    qr = None
    countdown_refresh = None

    def button(x, y, width, label, action, *, disabled=False):
        buttons.append([x, y, width, 68, label, action, False, disabled])

    if state.get("remoteJob"):
        description = "Tailscale is working on your request."
        button(32, 675, 265, "Back to Settings", "back-settings")
        countdown_refresh = 1
        message = "You can leave this screen while the action finishes."
    elif pending := state.get("pending"):
        description = CONFIRMATIONS[pending["action"]][1]
        if pending["action"] == "confirm-account":
            for index, line in enumerate(wrap("Account  " + pending["identity"][2], width=48, break_on_hyphens=False)):
                lines.append((32, 275 + 34 * index, line))
        button(32, 480, 216, "No", "no")
        button(272, 480, 216, "Yes", "yes")
        message = ""
    else:
        allowed = actions(state)
        labels = (
            ("begin-login", "Sign In to Tailscale"), ("cancel-login", "Cancel Sign-In"),
            ("confirm-account", "Confirm This Account"),
            ("enable-web", "Resume Remote Uploads" if phase == "paused" else "Enable Remote Uploads"),
            ("disable-web", "Pause Remote Uploads"), ("invite", "Pair Remote Phone"),
            ("sign-out", "Sign Out of Tailscale"), ("refresh", "Refresh"),
        )
        for index, (action, label) in enumerate(labels):
            button(32 + 398 * (index % 2), 298 + 88 * (index // 2), 378, label, action,
                   disabled=action != "refresh" and action not in allowed)
        button(32, 675, 265, "Back to Settings", "back-settings")
        if label := status.get("accountLabel"):
            lines.append((32, 263, "Account  " + (label if len(label) <= 48 else label[:47] + "…")))
        if not state["owner"] and not state.get("message"):
            message = "Remote controls are unavailable on this frame."
        qr = status.get("qr")
        if phase == "signing-in":
            description = "Scan the sign-in code with your phone to continue."
            if not qr:
                description = "Select Refresh to check whether the sign-in code is ready."
                message = state.get("message") or "Waiting for the Tailscale sign-in code."
        if invite := state.get("invite"):
            remaining = invite["expires"] - time.time()
            if remaining > 0 and "invite" in allowed:
                qr = invite["qr"]
                countdown_refresh = remaining
                description = "Scan this private invitation with a Tailscale-connected phone."
                message = "This invitation can be used once and expires in five minutes."
            elif remaining <= 0 and "invite" in allowed:
                message = "This pairing invitation expired. Use Pair Remote Phone to create another."
    return {"title": title, "description": description, "message": message, "buttons": buttons, "lines": lines,
            "remoteQr": qr, "countdownRefresh": countdown_refresh}


def identity(state):
    status = state["status"]
    return [status.get(key) for key in ("state", "nodeId", "accountLabel", "tailnet")]


def tap(state, action, api):
    if not any(row[5] == action and not row[7] for row in view(state)["buttons"]):
        return
    if action == "refresh":
        state.pop("invite", None)
        refresh(state, api)
        return
    if action == "no":
        state.pop("pending", None)
        return
    if action != "yes":
        if action in CONFIRMATIONS:
            state["pending"] = {"action": action, "identity": identity(state)}
        return

    pending = state.pop("pending")
    action = pending["action"]
    state.pop("invite", None)
    if not refresh(state, api):
        return
    if action not in actions(state) or pending["identity"] != identity(state):
        state["message"] = "Remote access changed. Review the current status and try again."
        return
    try:
        confirmation = CONFIRMATIONS[action][0]
        if action == "invite":
            result = api(INVITE, {"confirmation": confirmation})
            if not isinstance(result, dict):
                raise ValueError("Invalid remote invitation")
            qr = qr_image(result.get("qr"))
            expiry = result.get("expires")
            if not qr or type(expiry) is not int or not 0 < expiry - time.time() <= 305:
                raise ValueError("Invalid remote invitation")
            state["invite"] = {"qr": qr, "expires": expiry}
            return
        payload = {"action": action, "confirmation": confirmation}
        if action == "confirm-account":
            payload["nodeId"] = state["status"]["nodeId"]
        result = api(REMOTE, payload)
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise ValueError("Remote action failed")
        refresh(state, api)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        refresh(state, api)
        state["message"] = "Could not finish. Refresh status before trying again."
