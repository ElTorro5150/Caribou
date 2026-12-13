"""Exercise the Orange Pi's fixed local backup request and completion status."""

import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


MENU_PATH = Path(__file__).resolve().with_name("caribou-backup-menu.py")
SPEC = importlib.util.spec_from_file_location("caribou_backup_menu", MENU_PATH)
MENU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MENU)


def summary(path, *, timeout):
    assert path == "/api/status" and timeout == 3
    return {"backups": {"available": True, "lastBackupAt": 1788796800}}


def service(state="inactive", *, previous="100", result="success", loaded="loaded"):
    return {
        "ActiveState": state,
        "LoadState": loaded,
        "Result": result,
        "ExecMainExitTimestampMonotonic": previous,
    }


class OwnerBackupTests(unittest.TestCase):
    def test_waits_for_real_completion_and_starts_only_fixed_service(self):
        with (patch.object(MENU, "unit_status", side_effect=[
                  service(), service(), service(previous="0"),
                  service("activating", previous="0"), service(previous="200")]),
              patch.object(MENU.subprocess, "run") as run):
            state = MENU.initial("owner-backup", summary)
            self.assertEqual(MENU.view(state)["lines"][0][2][:21], "Last verified backup:")
            MENU.tap(state, "start-backup", summary)
            MENU.tap(state, "start-backup", summary)
            run.assert_called_once_with(
                ["/usr/bin/systemctl", "--no-block", "start", "steve-backup.service"],
                capture_output=True, check=True, timeout=2,
            )
            self.assertTrue(MENU.poll(state, summary))
            self.assertIn("request", state)
            self.assertTrue(MENU.poll(state, summary))
            self.assertEqual(MENU.view(state)["message"], "Backup is running.")
            self.assertTrue(MENU.poll(state, summary))
        self.assertNotIn("request", state)
        self.assertEqual(MENU.view(state)["message"], "Backup verified.")
        self.assertFalse(MENU.view(state)["buttons"][0][-1])

    def test_refuses_busy_missing_and_unknown_actions(self):
        for status in (service("activating"), service(loaded="not-found")):
            with (patch.object(MENU, "unit_status", return_value=status),
                  patch.object(MENU.subprocess, "run") as run):
                state = MENU.initial("owner-backup", summary)
                self.assertTrue(MENU.view(state)["buttons"][0][-1])
                MENU.tap(state, "start-backup", summary)
                MENU.tap(state, "restore", summary)
                run.assert_not_called()

    def test_restore_requires_review_and_pins_the_displayed_archive(self):
        archive = "steve-20261209T000000-000000Z.tar"
        with (patch.object(MENU, "latest", return_value=archive),
              patch.object(MENU, "restore_status", return_value=""),
              patch.object(MENU, "queue_restore") as queue):
            state = MENU.initial("owner-restore", summary)
            self.assertEqual(MENU.view(state)["buttons"][0][4], "Review Restore")
            MENU.tap(state, "apply", summary)
            queue.assert_not_called()
            MENU.tap(state, "review", summary)
            self.assertEqual(MENU.view(state)["buttons"][0][4], "Restart and Restore")
            MENU.tap(state, "apply", summary)
            queue.assert_called_once_with(archive)

    def test_start_failure_is_reported_without_success_message(self):
        with (patch.object(MENU, "unit_status", return_value=service()),
              patch.object(MENU.subprocess, "run", side_effect=subprocess.TimeoutExpired("systemctl", 2))):
            state = MENU.initial("owner-backup", summary)
            MENU.tap(state, "start-backup", summary)
        self.assertEqual(MENU.view(state)["message"], "Backup could not start.")
        self.assertFalse(MENU.poll(state, summary))


if __name__ == "__main__":
    unittest.main()
