import datetime as dt
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from steve5150 import display_control as control
from steve5150.tests import test_app as app_tests

SCHEDULE = {"enabled": True, "wakeTime": "07:30", "sleepTime": "19:30"}
BOOT = "test-boot"


class OverrideTests(unittest.TestCase):
    def timestamp(self, text):
        return int(dt.datetime.fromisoformat(text).replace(tzinfo=control.CHICAGO).timestamp())

    def test_override_holds_until_next_boundary_and_then_expires(self):
        issued = self.timestamp("2026-10-08T19:40")
        request = control.make_request("awake", SCHEDULE, now=issued, boot=BOOT)
        self.assertEqual(control.effective_request(request, SCHEDULE, now=issued+60, boot=BOOT)[0], "awake")
        expiry = self.timestamp("2026-10-09T07:30")
        self.assertEqual(control.effective_request(request, SCHEDULE, now=expiry-1, boot=BOOT)[1], expiry)
        self.assertEqual(control.effective_request(request, SCHEDULE, now=expiry, boot=BOOT)[0], "auto")

    def test_off_during_day_is_not_undone_by_timer(self):
        issued = self.timestamp("2026-10-08T12:00")
        request = control.make_request("asleep", SCHEDULE, now=issued, boot=BOOT)
        for offset in [60, 120, 3600]:
            self.assertEqual(control.effective_request(request, SCHEDULE, now=issued+offset, boot=BOOT)[0], "asleep")

    def test_reboot_and_changed_settings_clear_override(self):
        request = control.make_request("awake", SCHEDULE, now=100, boot=BOOT)
        self.assertEqual(control.effective_request(request, SCHEDULE, now=101, boot="new-boot")[0], "auto")
        changed = {**SCHEDULE, "sleepTime": "21:00"}
        self.assertEqual(control.effective_request(request, changed, now=101, boot=BOOT)[0], "auto")

    def test_disabled_or_equal_schedule_needs_resume(self):
        for schedule in [{**SCHEDULE, "enabled": False}, {**SCHEDULE, "sleepTime": "07:30"}]:
            request = control.make_request("asleep", schedule, now=100, boot=BOOT)
            self.assertEqual(control.effective_request(request, schedule, now=90000, boot=BOOT)[:2], ("asleep", None))
            request["mode"] = "auto"
            self.assertEqual(control.effective_request(request, schedule, now=90000, boot=BOOT)[0], "auto")

    def test_dst_nonexistent_time_skipped_and_fold_uses_next_occurrence(self):
        spring = self.timestamp("2026-03-08T01:00")
        self.assertEqual(control.next_boundary({**SCHEDULE, "wakeTime": "02:30"}, spring), self.timestamp("2026-03-08T19:30"))
        fall = dt.datetime(2026,11,1,1,45,tzinfo=control.CHICAGO,fold=0)
        expected = dt.datetime(2026,11,1,1,30,tzinfo=control.CHICAGO,fold=1)
        self.assertEqual(control.next_boundary({**SCHEDULE, "wakeTime": "01:30"}, int(fall.timestamp())), int(expected.timestamp()))

    def test_bad_data_and_stale_status_fail_closed(self):
        request = control.make_request("awake", SCHEDULE, now=100, boot=BOOT)
        for change in [{"mode": ["awake"]}, {"mode": "/bin/sh"}, {"issuedAt": True}, {"issuedAt": 999999}, {"requestId": "invalid"}]:
            self.assertEqual(control.effective_request({**request, **change}, SCHEDULE, now=101, boot=BOOT)[0], "auto")
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/"status.json"
            control.atomic_json(path, {"capabilityVersion":1,"bootId":BOOT,"updatedAt":100})
            self.assertFalse(control.status_payload(path, now=251, boot=BOOT)["ready"])
            self.assertTrue(control.status_payload(path, now=101, boot=BOOT)["ready"])
            path.write_text("x"*20000)
            self.assertIsNone(control.load_json(path))


class DisplayApiTests(unittest.TestCase):
    tearDown = app_tests.Steve5150AppTests.tearDown
    origin_headers = app_tests.Steve5150AppTests.origin_headers
    authenticate_test_client = app_tests.Steve5150AppTests.authenticate_test_client
    def setUp(self):
        app_tests.Steve5150AppTests.setUp(self)
        self.command_file = Path(self.tmp.name)/"control.json"
        self.status_file = Path(self.tmp.name)/"status.json"
        self.app.config.update(DISPLAY_CONTROL_FILE=str(self.command_file), DISPLAY_CONTROL_STATUS=str(self.status_file))
        self.boot_patch = patch("steve5150.display_control.boot_id", return_value=BOOT)
        self.boot_patch.start()
        self.addCleanup(self.boot_patch.stop)

    def ready(self):
        control.atomic_json(self.status_file, {"capabilityVersion":1,"bootId":BOOT,"updatedAt":int(time.time()),"applied":True,"mode":"auto"})

    def test_display_requests_require_auth_origin_readiness_and_whitelist(self):
        self.assertEqual(self.client.get("/api/display-control").status_code, 401)
        self.assertEqual(self.client.post("/api/display-control", headers=self.origin_headers(), json={"mode":"awake"}).status_code, 401)
        self.authenticate_test_client()
        self.assertEqual(self.client.post("/api/display-control", headers={"Origin":"https://evil.example"}, json={"mode":"awake"}).status_code, 403)
        self.assertEqual(self.client.post("/api/display-control", headers=self.origin_headers(), json={"mode":"awake"}).status_code, 503)
        self.ready()
        for payload in [[], None, {"mode":"reboot"}, {"mode":["awake"]}]:
            response = self.client.post("/api/display-control", headers=self.origin_headers(), data=json.dumps(payload), content_type="application/json")
            self.assertEqual(response.status_code, 400)
        self.assertFalse(self.command_file.exists())

    def test_valid_request_is_persisted_but_not_falsely_confirmed(self):
        self.authenticate_test_client()
        self.ready()
        response = self.client.post("/api/display-control", headers=self.origin_headers(), json={"mode":"awake"})
        self.assertEqual(response.status_code, 202)
        saved = control.load_json(self.command_file)
        self.assertEqual(saved["mode"], "awake")
        self.assertEqual(saved["requestId"], response.get_json()["requestId"])
        self.assertIsNone(self.client.get("/api/display-control").get_json()["requestId"])
        result = self.client.post("/api/display-schedule", headers=self.origin_headers(), json={**SCHEDULE,"wakeTime":"08:00"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(control.load_json(self.command_file)["mode"], "auto")
