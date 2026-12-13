import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


class SystemHelperTests(unittest.TestCase):
    def setUp(self):
        spec=importlib.util.spec_from_file_location("root_system",Path(__file__).parents[1]/"steve-system-control.py")
        self.helper=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.helper)

    def test_only_fixed_actions_and_dry_run_never_executes(self):
        with patch.object(self.helper.subprocess,"run") as run:
            for action in ["restart-frameos","restart-uploader","reboot","shutdown"]:
                self.assertTrue(self.helper.perform(action,dry_run=True)["dryRun"])
            for action in ["shell","restart ssh","reboot; echo test"]:
                with self.assertRaises(ValueError):self.helper.perform(action,dry_run=True)
            run.assert_not_called()

    def test_uploader_restart_is_deferred_and_does_not_restart_frameos_or_network(self):
        command=self.helper.perform('restart-uploader',dry_run=True)['command']
        self.assertEqual(command[0],'/usr/bin/systemd-run')
        self.assertIn('--on-active=2s',command)
        self.assertEqual(command[-4:],['/usr/bin/systemctl','try-restart','steve5150-app.service','steve5150-remote.service'])

    @unittest.skipUnless(sys.platform.startswith("linux"),"Real flock and directory fsync are verified on the Linux runner")
    def test_fixed_commands_and_repeat_requests_are_blocked(self):
        for action,command in self.helper.COMMANDS.items():
            with tempfile.TemporaryDirectory() as td, patch.object(self.helper,"STATE_DIR",Path(td)), patch.object(self.helper,"trusted_state_directory",return_value=True), patch.object(self.helper.os,"geteuid",return_value=0), patch.object(self.helper.time,"time",return_value=1000), patch.object(self.helper.subprocess,"run") as run:
                self.assertTrue(self.helper.perform(action)["ok"])
                run.assert_called_once_with(command,check=True,timeout=20,capture_output=True)
                self.assertEqual(self.helper.perform(action)["error"],"cooldown")
                self.assertEqual(run.call_count,1)

    @unittest.skipUnless(sys.platform.startswith("linux"),"Root helper filesystem checks run on Linux")
    def test_failed_command_remains_reserved_and_corrupt_state_fails_closed(self):
        with tempfile.TemporaryDirectory() as td, patch.object(self.helper,"STATE_DIR",Path(td)), patch.object(self.helper,"trusted_state_directory",return_value=True), patch.object(self.helper.os,"geteuid",return_value=0), patch.object(self.helper.time,"time",return_value=1000), patch.object(self.helper.subprocess,"run",side_effect=subprocess.CalledProcessError(1,"systemctl")) as run:
            with self.assertRaises(subprocess.CalledProcessError):self.helper.perform("reboot")
            self.assertEqual(self.helper.perform("reboot")["error"],"cooldown")
            (Path(td)/"last-action.json").write_text('{}')
            with self.assertRaises(ValueError):self.helper.perform("reboot")
            self.assertEqual(run.call_count,1)

    @unittest.skipUnless(sys.platform.startswith("linux"),"Root UID checks run on Linux")
    def test_unprivileged_or_unsafe_state_cannot_execute(self):
        with patch.object(self.helper.os,"geteuid",return_value=1000), patch.object(self.helper.subprocess,"run") as run:
            with self.assertRaises(PermissionError):self.helper.perform("reboot")
            run.assert_not_called()

        with patch.object(self.helper.os,"geteuid",return_value=0), patch.object(self.helper,"trusted_state_directory",return_value=False), patch.object(self.helper.subprocess,"run") as run:
            with self.assertRaises(PermissionError):self.helper.perform("reboot")
            run.assert_not_called()

    @unittest.skipUnless(sys.platform.startswith("linux"),"Concurrent flock enforcement is verified on Linux")
    def test_concurrent_request_cannot_execute(self):
        import fcntl
        with tempfile.TemporaryDirectory() as td, patch.object(self.helper,"STATE_DIR",Path(td)), patch.object(self.helper,"trusted_state_directory",return_value=True), patch.object(self.helper.os,"geteuid",return_value=0), patch.object(self.helper.subprocess,"run") as run:
            with (Path(td)/"lock").open("w") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):self.helper.perform("shutdown")
            run.assert_not_called()
