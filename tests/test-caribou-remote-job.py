"""Exercise remote action handoff, completion, and timeout without Tailscale."""

from contextlib import nullcontext
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SOURCE = Path(__file__).resolve().parents[1]
PROFILE = SOURCE / "image/orange-pi-4-pro"
MENU = runpy.run_path(str(PROFILE / "caribou-remote-menu.py"))
REMOTE = MENU["REMOTE"]


class RemoteJobTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=SOURCE, prefix=".remote-job-test-")
        self.addCleanup(temp.cleanup)
        if os.name == "nt":
            with patch.dict(sys.modules, {"fcntl": SimpleNamespace()}):
                self.jobs = runpy.run_path(str(PROFILE / "caribou-remote-job.py"))
        else:
            self.jobs = runpy.run_path(str(PROFILE / "caribou-remote-job.py"))
        self.state = self.jobs["run_job"].__globals__
        root = Path(temp.name)
        self.calls = []
        self.started = []
        self.now = 90000
        self.remote = {"state": "paused", "url": "https://frame.example.ts.net", "connected": True,
                       "canEnable": True, "installed": True}
        self.state.update(WORK_DIR=root, JOB=root / "job.json", LOCK=root / "job.lock",
                          launch_job=self.started.append, time=SimpleNamespace(monotonic=lambda: self.now),
                          runpy=SimpleNamespace(run_path=self.worker_module))
        if os.name == "nt":
            self.state["job_lock"] = nullcontext

    def worker_module(self, path):
        if path == self.jobs["SETUP"]:
            return {"frame_settings_api": self.settings_api}
        if path == self.jobs["MENU"]:
            return MENU
        self.fail(f"Unexpected worker module {path}")

    def settings_api(self, route, payload=None, *, timeout=None):
        self.calls.append((route, payload, timeout))
        self.assertEqual(route, REMOTE)
        if payload is None:
            return {"localOwner": True, "remoteAccess": self.remote.copy()}
        self.assertEqual(payload, {"action": "enable-web", "confirmation": "Enable"})
        self.remote.update(state="connected", webEnabled=True, canEnable=False)
        return {"ok": True}

    def draft(self):
        draft = MENU["initial"]("remote", self.settings_api)
        MENU["tap"](draft, "enable-web", self.settings_api)
        return draft

    def test_start_is_async_and_opening_again_attaches_single_job(self):
        first = self.draft()
        first["invite"] = {"qr": "private-old-invitation", "expires": 90000}
        self.calls.clear()
        self.assertTrue(self.jobs["start_remote_job"](first))
        ident = first["remoteJob"]
        self.assertEqual(self.started, [ident])
        self.assertEqual(self.calls, [])
        self.assertNotIn("private-old-invitation", self.state["JOB"].read_text())
        if os.name == "posix":
            self.assertEqual(self.state["JOB"].stat().st_mode & 0o777, 0o600)
        page = MENU["view"](first)
        self.assertEqual(page["countdownRefresh"], 1)
        self.assertEqual([row[5] for row in page["buttons"]], ["back-settings"])
        self.assertIsNone(page["remoteQr"])
        self.assertFalse(self.jobs["poll_remote_job"](first))

        second = self.draft()
        self.assertTrue(self.jobs["start_remote_job"](second))
        self.assertEqual(second["remoteJob"], ident)
        self.assertEqual(self.started, [ident])
        reopened = {"step": "remote", "owner": False, "status": {}}
        self.assertTrue(self.jobs["poll_remote_job"](reopened))
        self.assertEqual(reopened["remoteJob"], ident)

    def test_worker_rechecks_fresh_state_finishes_once_and_poll_cleans_up(self):
        draft = self.draft()
        self.calls.clear()
        self.jobs["start_remote_job"](draft)
        ident = draft["remoteJob"]
        self.jobs["run_job"]("a" * 32)
        self.assertEqual(self.calls, [])
        self.jobs["run_job"](ident)
        self.jobs["run_job"](ident)
        self.assertEqual(self.calls, [
            (REMOTE, None, 15),
            (REMOTE, {"action": "enable-web", "confirmation": "Enable"}, 130),
            (REMOTE, None, 15),
        ])
        self.assertTrue(self.jobs["poll_remote_job"](draft))
        self.assertFalse(self.state["JOB"].exists())
        self.assertNotIn("remoteJob", draft)
        self.assertEqual(draft["status"]["state"], "connected")
        self.assertFalse(self.jobs["poll_remote_job"](draft))

    def test_changed_readiness_does_not_call_post(self):
        draft = self.draft()
        self.calls.clear()
        self.jobs["start_remote_job"](draft)
        self.remote.update(state="https-setup-required", canEnable=False)
        self.jobs["run_job"](draft["remoteJob"])
        self.jobs["poll_remote_job"](draft)
        self.assertEqual(self.calls, [(REMOTE, None, 15)])
        self.assertIn("changed", MENU["view"](draft)["message"])

    def test_expiry_and_partial_launch_do_not_retry_the_action(self):
        draft = self.draft()
        self.calls.clear()
        self.jobs["start_remote_job"](draft)
        ident = draft["remoteJob"]
        self.now += self.jobs["JOB_TIMEOUT"]
        self.assertTrue(self.jobs["poll_remote_job"](draft))
        self.assertNotIn("remoteJob", draft)
        self.jobs["run_job"](ident)
        self.assertEqual(self.calls, [])
        self.assertIn("Refresh status", MENU["view"](draft)["message"])

        draft = self.draft()
        self.state["launch_job"] = Mock(side_effect=subprocess.TimeoutExpired("systemd-run", 5))
        self.assertTrue(self.jobs["start_remote_job"](draft))
        self.assertFalse(self.state["JOB"].exists())
        self.assertNotIn("remoteJob", draft)

    def test_launch_uses_fixed_unit_and_opaque_job_id(self):
        ident = "f" * 32
        with patch.object(subprocess, "run") as execute:
            self.jobs["launch_job"](ident)
        args = execute.call_args.args[0]
        self.assertIn("--no-block", args)
        self.assertIn("--unit=caribou-remote-job.service", args)
        self.assertEqual(args[-2:], [self.jobs["WORKER"], ident])
        self.assertEqual(execute.call_args.kwargs["timeout"], 5)


if __name__ == "__main__":
    unittest.main()
