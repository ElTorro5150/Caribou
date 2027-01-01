"""Read-only CSMP Security & Updates status tests. No system updater required."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from steve5150 import app, db


class UpdatePanelTests(unittest.TestCase):
    def setUp(self):
        self.trusted = self.enterContext(patch.object(app.system_control, "trusted_file", return_value=True))
        self.public = dict(state="pending", lastCheck="2026-12-18 20:10", nextRun="",
                           available=3, message="Choose a time.", rebootRequired=False, attention=True)
        self.read = Mock(return_value={**self.public, "private": "internal diagnostic"})
        self.write = Mock(side_effect=AssertionError("CSMP must never request an update"))
        self.loader = self.enterContext(patch.object(app.runpy, "run_path", return_value={
            "status": self.read, "request": self.write,
        }))

    def test_projection_is_read_only_and_uses_trusted_client(self):
        self.assertEqual(app._security_updates_status(), self.public)
        client = Path("/usr/local/libexec/caribou-updates/client.py")
        self.trusted.assert_called_once_with(client)
        self.loader.assert_called_once_with(str(client))
        self.read.assert_called_once_with()
        self.write.assert_not_called()

    def test_missing_or_broken_client_never_leaks_diagnostics(self):
        self.trusted.return_value = False
        self.assertIsNone(app._security_updates_status())
        self.loader.assert_not_called()
        self.trusted.return_value = True
        self.read.side_effect = OSError("internal diagnostic")
        self.assertIsNone(app._security_updates_status())
        self.write.assert_not_called()

    def test_bad_snapshots_are_not_published(self):
        for value in (None, [], {}, {**self.public, "attention": "False"},
                      {**self.public, "available": -1}, {**self.public, "available": True},
                      {**self.public, "rebootRequired": 0}, {**self.public, "message": "\nlog"},
                      {**self.public, "state": ["pending"]}, {**self.public, "lastCheck": "a" * 65}):
            with self.subTest(value=value):
                self.read.return_value = value
                self.assertIsNone(app._security_updates_status())

    def create_client(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        database = root / "status.sqlite3"
        application = app.create_app({"TESTING": True, "ASSETS_DIR": str(root), "DATABASE": str(database),
                                      "HOME_ACCESS_MODE": False})
        client = application.test_client()
        return client, database

    def authenticate(self, client, database):
        db.add_credential(database, credential_id="fixture", public_key=b"mock", sign_count=0,
                          transports=["internal"], device_name="Fixture", aaguid=None, backed_up=False)
        client.set_cookie(app.SESSION_COOKIE, db.create_session(database, "fixture", ttl_seconds=300))

    def test_security_install_temporarily_gates_reboot_and_shutdown(self):
        client, database = self.create_client()
        self.authenticate(client, database)
        marker = database.parent / "installing"
        self.enterContext(patch.object(app, "UPDATE_INSTALLING", marker))
        actions = app.system_control.CONFIRMATIONS
        self.enterContext(patch.object(app.system_control, "capabilities",
                                      return_value={"ready": True, "actions": list(actions)}))
        dispatch = self.enterContext(patch.object(app.system_control, "request_action", return_value={"ok": True}))
        route = "/api/system-control"

        def request(action):
            return client.post(route, headers={"Origin": client.application.config["ORIGIN"]},
                               json={"action": action, "confirmation": actions[action]})

        self.assertIn("shutdown", client.get(route).get_json()["actions"])
        marker.touch()
        for action in ("reboot", "shutdown"):
            response = request(action)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.get_json()["error"], "security_update_in_progress")
        dispatch.assert_not_called()
        capability = client.get(route).get_json()
        self.assertTrue(capability["powerPaused"])
        self.assertEqual(set(capability["actions"]), {"restart-frameos", "restart-uploader"})
        marker.unlink()
        self.assertEqual(set(client.get(route).get_json()["actions"]), set(actions))
        self.assertEqual(request("shutdown").status_code, 202)
        dispatch.assert_called_once_with("shutdown")

    def test_status_stays_authenticated_and_read_only(self):
        client, database = self.create_client()
        route = "/api/status"
        self.assertEqual(client.get(route).status_code, 401)
        self.loader.assert_not_called()
        self.authenticate(client, database)
        for name in ("network_addresses", "get_frameos_status", "backup_panel_status",
                     "backup_status", "storage_status"):
            self.enterContext(patch.object(app, name, return_value={}))
        self.enterContext(patch.object(app.display_control, "status_payload", return_value={}))
        response = client.get(route)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.get_json()["securityUpdates"], self.public)
        self.assertEqual(client.post(route, json={"action": "now"}).status_code, 405)
        self.read.side_effect = RuntimeError("internal diagnostic")
        response = client.get(route)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()["securityUpdates"])
        self.assertIn("photos", response.get_json())
        self.assertNotIn(b"internal diagnostic", response.data)
        self.write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
