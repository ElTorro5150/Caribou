import json
import subprocess
import unittest
from unittest.mock import patch

from steve5150 import db, diagnostics
from steve5150.tests import test_app as app_tests


class NetworkTests(unittest.TestCase):
    def test_only_local_ipv4_addresses_are_returned_without_mac_details(self):
        data = [{"ifname": "lo", "flags": ["LOOPBACK"], "addr_info": [{"family": "inet", "local": "127.0.0.1"}]},
                {"ifname": "wlan0", "address": "private-mac", "flags": ["UP", "LOWER_UP"], "addr_info": [
                    {"family": "inet", "local": "192.168.123.217"},
                    {"family": "inet", "local": "169.254.1.1"},
                    {"family": "inet6", "local": "::1"}]}]
        with patch.object(diagnostics.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(data))) as command:
            result = diagnostics.network_addresses()
        self.assertEqual(result, {"available": True, "addresses": [{"interface": "wlan0", "address": "192.168.123.217", "label": "Wi-Fi"}]})
        command.assert_called_once_with(["ip", "-j", "-4", "address", "show", "up"], capture_output=True, text=True, check=True, timeout=2)

    def test_missing_tool_timeout_and_bad_response_degrade_cleanly(self):
        for error in [FileNotFoundError(), subprocess.TimeoutExpired("ip", 2), subprocess.CalledProcessError(1, "ip")]:
            with patch.object(diagnostics.subprocess, "run", side_effect=error):
                self.assertEqual(diagnostics.network_addresses(), {"available": False, "addresses": []})
        for raw in ["bad json", "{}", '[{"addr_info":[{"family":"inet","local":"bad"}]}]']:
            with patch.object(diagnostics.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, raw)):
                self.assertFalse(diagnostics.network_addresses()["available"])


class StatusDiagnosticsTests(unittest.TestCase):
    setUp = app_tests.Steve5150AppTests.setUp
    tearDown = app_tests.Steve5150AppTests.tearDown
    authenticate_test_client = app_tests.Steve5150AppTests.authenticate_test_client

    def test_private_status_does_not_collect_diagnostics_before_authentication(self):
        with patch("steve5150.app.network_addresses") as network:
            self.assertEqual(self.client.get("/api/status").status_code, 401)
        network.assert_not_called()

    def test_upload_history_ignores_later_failed_upload_and_other_events(self):
        self.authenticate_test_client()
        for timestamp, event, result in [(100, "upload", "success"), (200, "upload", "rejected"), (300, "weather_refresh", "success")]:
            with patch.object(db, "now", return_value=timestamp):
                db.write_audit(self.db_path, event=event, result=result, original_filename="private-photo.jpg")
        with patch("steve5150.app.network_addresses", return_value={"available": False, "addresses": []}), patch("steve5150.app.display_control.status_payload", return_value={"ready": False, "applied": False}):
            response = self.client.get("/api/status")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["lastUploadAt"], 100)
        self.assertTrue(payload["uploader"]["available"])
        self.assertFalse(payload["network"]["available"])
        self.assertFalse(payload["display"]["ready"])
        self.assertNotIn("private-photo.jpg", response.get_data(as_text=True))

    def test_no_successful_upload_is_not_invented(self):
        self.assertIsNone(db.last_successful_upload(self.db_path))
