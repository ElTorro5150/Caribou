import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from steve5150 import display_control


class RootHelperTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("root_display_schedule", Path(__file__).parents[1] / "steve-display-schedule.py")
        self.helper = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.helper
        with patch.dict(sys.modules, {"display_control": display_control}):
            spec.loader.exec_module(self.helper)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.helper.CONTROL_FILE = self.root / "request.json"
        self.helper.STATUS_FILE = self.root / "status.json"
        self.helper.BRIGHTNESS = self.root / "root-owned-brightness"
        self.helper.BRIGHTNESS.touch()
        self.schedule = {"enabled": True, "wakeTime": "07:30", "sleepTime": "19:30"}
        self.schedule_path = self.root / "schedule.json"
        display_control.atomic_json(self.schedule_path, self.schedule)
        self.now = int(display_control.dt.datetime(2026, 10, 8, 20, 0, tzinfo=display_control.CHICAGO).timestamp())

    def run_helper(self, mode=None, *, dry_run=False, failure=False):
        if mode:
            display_control.atomic_json(self.helper.CONTROL_FILE, display_control.make_request(mode, self.schedule, now=self.now, boot="boot"))
        argv = ["helper", "--release", str(self.root), "--schedule-file", str(self.schedule_path), "--now", "2026-10-08T20:00"]
        if dry_run:
            argv.append("--dry-run")
        with patch.object(sys, "argv", argv), patch.object(self.helper, "boot_id", return_value="boot"), patch.object(self.helper.subprocess, "run") as run:
            if failure:
                run.side_effect = subprocess.CalledProcessError(1, "brightness")
                with self.assertRaises(subprocess.CalledProcessError):
                    self.helper.main()
            else:
                self.helper.main()
            return run

    def test_manual_wake_runs_only_fixed_command_and_confirms_matching_request(self):
        run = self.run_helper("awake")
        run.assert_called_once_with([str(self.helper.BRIGHTNESS), "-s", "1"], check=True, timeout=10)
        status = display_control.load_json(self.helper.STATUS_FILE)
        self.assertTrue(status["applied"])
        self.assertEqual(status["requestId"], display_control.load_json(self.helper.CONTROL_FILE)["requestId"])
        self.assertEqual(status["mode"], "awake")

    def test_resume_uses_schedule_and_off_uses_fixed_zero(self):
        for mode in ["auto", "asleep"]:
            run = self.run_helper(mode)
            run.assert_called_once_with([str(self.helper.BRIGHTNESS), "-s", "0"], check=True, timeout=10)

    def test_brightness_failure_never_confirms_success(self):
        self.run_helper("awake", failure=True)
        status = display_control.load_json(self.helper.STATUS_FILE)
        self.assertFalse(status["applied"])
        self.assertIsNone(status["screenAwake"])
        self.assertEqual(status["error"], "brightness_failed")

    def test_dry_run_does_not_execute_or_write_status(self):
        run = self.run_helper("awake", dry_run=True)
        run.assert_not_called()
        self.assertFalse(self.helper.STATUS_FILE.exists())

    def test_expired_and_malformed_requests_follow_schedule(self):
        expired = display_control.make_request("awake", self.schedule, now=self.now-86400, boot="boot")
        for request in [expired, {"mode": "/bin/sh", "command": "malicious"}]:
            display_control.atomic_json(self.helper.CONTROL_FILE, request)
            run = self.run_helper()
            run.assert_called_once_with([str(self.helper.BRIGHTNESS), "-s", "0"], check=True, timeout=10)


    def test_foreign_timezone_schedule_keeps_0500_local_wake(self):
        import datetime as dt
        from zoneinfo import ZoneInfo
        schedule_file=self.root/"foreign-schedule.json"
        schedule_file.write_text('{"enabled":true,"wakeTime":"05:00","sleepTime":"19:30","timezone":"Europe/London"}')
        schedule=self.helper.load_schedule_file(schedule_file)
        self.assertEqual(schedule.timezone,"Europe/London")
        self.assertFalse(self.helper.should_be_awake(schedule,dt.datetime(2026,10,9,4,59,tzinfo=ZoneInfo("Europe/London"))))
        self.assertTrue(self.helper.should_be_awake(schedule,dt.datetime(2026,10,9,5,0,tzinfo=ZoneInfo("Europe/London"))))
