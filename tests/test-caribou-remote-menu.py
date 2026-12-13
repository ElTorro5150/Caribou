"""Exercise native Tailscale setup through the settings panel protocol."""

from base64 import b64encode
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch


PROFILE = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"
MENU = runpy.run_path(str(PROFILE / "caribou-remote-menu.py"))
REMOTE = MENU["REMOTE"]
INVITE = MENU["INVITE"]
TIME = 1900000000
TAILNET = "https://caribou.example.ts.net"


def qr(fixture):
    return MENU["PNG_PREFIX"] + b64encode(b"\x89PNG\r\n\x1a\n" + fixture).decode("ascii")


class RemoteMenuTest(unittest.TestCase):
    def setUp(self):
        self.owner = True
        self.status = {"state": "needs-sign-in", "installed": True, "connected": False}
        self.calls = []
        self.action_response = {"ok": True}
        self.on_action = lambda _: None
        self.state = MENU["initial"]("remote", self.api)

    def api(self, path, payload=None):
        self.calls.append((path, payload))
        if path == REMOTE and payload is None:
            return {"remoteAccess": self.status.copy(), "localOwner": self.owner}
        if path == REMOTE:
            self.on_action(payload)
            return self.action_response
        if path == INVITE:
            return {"expires": TIME + 300, "qr": qr(b"invite"), "url": TAILNET + "/?pair=fixture-secret"}
        self.fail(f"Unexpected route {path}")

    def tap(self, action):
        MENU["tap"](self.state, action, self.api)
        return MENU["view"](self.state)

    def confirm(self, action):
        self.tap(action)
        return self.tap("yes")

    def enabled(self):
        return {row[5] for row in MENU["view"](self.state)["buttons"] if not row[7]}

    def test_sign_in_and_cancel_require_yes(self):
        pending = self.tap("begin-login")
        self.assertEqual({row[4] for row in pending["buttons"]}, {"Yes", "No"})
        self.tap("no")
        self.assertEqual(self.calls, [(REMOTE, None)])
        self.on_action = lambda _: self.status.update(state="signing-in", loginQr=qr(b"login"),
                                                      loginUrl="https://login.tailscale.com/a/fixture-only")
        page = self.confirm("begin-login")
        self.assertIn((REMOTE, {"action": "begin-login", "confirmation": "Sign in"}), self.calls)
        self.assertEqual(page["remoteQr"], qr(b"login"))
        self.assertNotIn("fixture-only", json.dumps(self.state))
        self.assertIn("cancel-login", self.enabled())
        self.assertNotIn("begin-login", self.enabled())
        self.on_action = lambda _: self.status.update(state="needs-sign-in")
        self.assertIsNone(self.confirm("cancel-login")["remoteQr"])
        self.assertIn((REMOTE, {"action": "cancel-login", "confirmation": "Cancel"}), self.calls)

    def test_account_confirmation_never_reuses_stale_identity(self):
        self.status.update(state="confirm-account", connected=True, canConfirm=True,
                           nodeId="node-original", accountLabel="person@example.test")
        self.tap("refresh")
        page = self.tap("confirm-account")
        self.assertIn("person@example.test", page["lines"][0][2])
        self.status.update(nodeId="node-current", accountLabel="other@example.test")
        result = self.tap("yes")
        self.assertIn("changed", result["message"])
        self.assertTrue(all(payload is None for _, payload in self.calls))
        self.on_action = lambda _: self.status.update(state="paused", canConfirm=False, canEnable=True)
        self.confirm("confirm-account")
        self.assertIn((REMOTE, {"action": "confirm-account", "confirmation": "Connect", "nodeId": "node-current"}),
                      self.calls)

    def test_invite_requires_current_ready_uploader_and_expires_on_screen(self):
        with patch.object(MENU["time"], "time", return_value=TIME) as stamp:
            self.status.update(state="connected", connected=True, webEnabled=True, url=TAILNET, accessQr=qr(b"access"))
            self.assertEqual(self.tap("refresh")["remoteQr"], qr(b"access"))
            self.tap("invite")
            self.status.update(state="paused", webEnabled=False)
            self.assertIsNone(self.tap("yes")["remoteQr"])
            self.assertFalse(any(path == INVITE for path, _ in self.calls))
            self.status.update(state="connected", webEnabled=True)
            self.tap("refresh")
            invite = self.confirm("invite")
            self.assertIn((INVITE, {"confirmation": "Pair"}), self.calls)
            self.assertEqual(invite["remoteQr"], qr(b"invite"))
            self.assertEqual(invite["countdownRefresh"], 300)
            self.assertNotIn("fixture-secret", json.dumps(self.state))
            stamp.return_value += 300
            page = MENU["view"](self.state)
            self.assertEqual(page["remoteQr"], qr(b"access"))
            self.assertIn("expired", page["message"])
            self.assertIsNone(page["countdownRefresh"])

    def test_resume_pause_and_sign_out_use_shared_confirmation_actions(self):
        self.status.update(state="paused", connected=True, canEnable=True, url=TAILNET)
        page = self.tap("refresh")
        self.assertEqual(next(row[4] for row in page["buttons"] if row[5] == "enable-web"), "Resume Remote Uploads")
        self.on_action = lambda _: self.status.update(state="connected", webEnabled=True, canEnable=False)
        self.confirm("enable-web")
        self.assertIn((REMOTE, {"action": "enable-web", "confirmation": "Enable"}), self.calls)
        self.on_action = lambda _: self.status.update(state="paused", webEnabled=False, canEnable=True)
        self.confirm("disable-web")
        self.assertIn((REMOTE, {"action": "disable-web", "confirmation": "Pause"}), self.calls)
        self.on_action = lambda _: self.status.update(state="needs-sign-in", connected=False, canEnable=False)
        self.confirm("sign-out")
        self.assertIn((REMOTE, {"action": "sign-out", "confirmation": "Sign out"}), self.calls)
        self.assertIn("begin-login", self.enabled())

    def test_owner_scope_and_controller_failures_disable_actions(self):
        self.status.update(state="connected", connected=True, webEnabled=True, url=TAILNET, accessQr=qr(b"access"))
        self.owner = False
        self.assertIsNone(self.tap("refresh")["remoteQr"])
        self.assertEqual(self.enabled(), {"refresh", "back-settings"})
        self.confirm("sign-out")
        self.assertTrue(all(payload is None for _, payload in self.calls))

        self.owner = True
        self.tap("refresh")
        self.tap("sign-out")
        self.owner = False
        self.tap("yes")
        self.assertTrue(all(payload is None for _, payload in self.calls))

        self.owner = True
        self.status["state"] = "bad-backend-state"
        self.assertIn("unavailable", self.tap("refresh")["message"])
        self.assertEqual(self.enabled(), {"refresh", "back-settings"})

    def test_invalid_qr_is_not_transmitted_in_view(self):
        self.status.update(state="signing-in", loginUrl="https://login.tailscale.com/a/fixture",
                           loginQr="data:image/png;base64,<script>")
        self.assertIsNone(self.tap("refresh")["remoteQr"])


if __name__ == "__main__":
    unittest.main()
