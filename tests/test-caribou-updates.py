"""Cross-platform tests. Never run APT, systemctl or change the real clock."""
import copy
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro/updates"
U = runpy.run_path(str(BASE / "updater.py"))
C, P, D = U["client"], U["policy"], U["debian"]
ZONE = ZoneInfo("America/Chicago")
SLEEP = ("19:30", "07:30")


def ts(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=ZONE).timestamp())


class Policy(unittest.TestCase):
    def test_real_window_and_minimum_margin(self):
        night = (ts("2026-12-18T19:30"), ts("2026-12-19T07:30"))
        for clock in ("2026-12-18T19:29", "2026-12-18T19:30", "2026-12-19T00:00", "2026-12-19T07:09"):
            self.assertEqual(P["window"](ts(clock), ZONE, SLEEP), night)
        for clock in ("2026-12-19T07:10", "2026-12-19T07:30", "2026-12-19T18:00"):
            self.assertGreater(P["window"](ts(clock), ZONE, SLEEP)[0], ts(clock))

    def test_daytime_sleep_short_window_and_disabled(self):
        t = ts("2026-12-18T09:30")
        self.assertEqual(P["window"](t, ZONE, ("08:00", "15:10"))[1], ts("2026-12-18T15:10"))
        for span in (None, ("09:00", "09:00"), ("09:00", "09:20")):
            self.assertIsNone(P["window"](t, ZONE, span))

    def test_dst_spring_and_fall(self):
        for date, hours in (("2026-03-08", 11), ("2026-11-01", 13)):
            a, b = P["window"](ts(date+"T00:25"), ZONE, SLEEP)
            self.assertEqual(b - a, 3600 * hours)
        for value in ("2026-03-08T02:00", "2026-11-01T01:45", "2026-02-30T14:30",
                      "2026-01-02T24:10", "2026-01-02T00:20:00Z", None, True):
            with self.assertRaises(ValueError):
                C["wall_time"](value, ZONE)
        # Don't infer a missing wake time during a clock change.
        self.assertGreater(P["window"](ts("2026-03-08T00:25"), ZONE, ("19:30", "02:15"))[0],
                           ts("2026-03-08T02:15"))

    def test_fresh_confirmed_sleep_only(self):
        status = dict(bootId="abc", timezone=ZONE.key, applied=True, updatedAt=100, screenAwake=False)
        self.assertTrue(P["asleep"](status, 110, "abc", ZONE))
        for k, v in dict(bootId="old", timezone="UTC", applied=False, temporaryWake=True,
                         screenAwake=None, error="unavailable", localRecoveryActive=True, updatedAt=111).items():
            self.assertFalse(P["asleep"]({**status,k:v}, 110, "abc", ZONE))
        self.assertFalse(P["asleep"](status, 251, "abc", ZONE))

    def test_actions_are_bounded(self):
        now = ts("2026-12-18T12:00")
        for action, value in (("shell",None),("now","--dry-run"),("schedule","2026-12-18T11:00"),
                              ("schedule","2027-01-29T09:30"),("schedule","2026-12-18T12:00")):
            with self.assertRaises(ValueError):
                C["enqueue"]({}, action, value, now, ZONE)
        data = {}
        C["enqueue"](data, "now", None, now, ZONE)
        with self.assertRaises(ValueError):
            C["enqueue"](data, "schedule", "2026-12-18T13:00", now, ZONE)

    def test_time_zone_change_cancels_one_shot(self):
        before = ts("2026-12-18T12:00")
        data = {}
        C["enqueue"](data, "schedule", "2026-12-18T13:00", before, ZONE)
        self.assertEqual(P["select"](data, before, ZoneInfo("America/Denver"), None, False),"missed")

    def test_invalid_settings_never_authorize_an_install(self):
        for bad in ({"enabled":1},{"enabled":"true"},{"wakeTime":"7:30"},{"sleepTime":"07:30"},
                    {"sleepTime":"24:00"},{"enabled":False},{"enabled":None}):
            info = dict(enabled=True,wakeTime="07:30",sleepTime="19:30",timezone=ZONE.key)
            with patch.dict(C["settings"].__globals__, read=lambda _: {**info,**bad}):
                self.assertEqual(C["settings"](), (ZONE,None))


class Worker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = ts("2026-12-18T19:30")
        self.schedule, self.dark, self.reboot = SLEEP, True, False
        self.root = Path(tmp.name)
        self.state = {}
        self.count, self.held = 3, 0
        self.refresh = Mock()
        self.install = Mock(side_effect=self.apply)
        self.saved = {}
        self.marker = self.root/"installing"
        self.busy = False
        self.enterContext(patch.dict(U["tick"].__globals__, ROOT=self.root, MARKER=self.marker,
                          dark=lambda *args:self.dark, blocked=lambda:self.busy))
        self.enterContext(patch.dict(C, read=lambda p,default=None:copy.deepcopy(self.saved.get(p.name, default)),
                          save=self.put, status=lambda:self.saved.get("status.json",{}),
                          settings=lambda:(ZONE,self.schedule), REBOOT=SimpleNamespace(is_file=lambda:self.reboot)))
        self.enterContext(patch.dict(D, refresh=self.refresh, inventory=lambda:(self.count,self.held), install=self.install))

    def apply(self):
        self.assertEqual(self.saved["status.json"]["state"], "installing")
        self.assertTrue(self.marker.exists())
        self.count = self.held

    def tick(self, seconds=0):
        self.now += seconds
        return U["tick"](lambda:self.now)

    def put(self, path, data, *args):
        self.saved[path.name] = copy.deepcopy(data)

    def enqueue(self, action, when=None):
        C["enqueue"](self.saved.setdefault("state.json",{}), action, when, self.now, ZONE)

    def test_portal_claim_blocks_during_refresh_and_releases_install_marker(self):
        claim = self.root / "display-claimed"
        # Exercise the race between final scheduling authorization and install.
        self.refresh.side_effect = lambda:claim.touch()
        with patch.dict(U["tick"].__globals__, PORTAL=claim):
            self.tick()
            self.install.assert_not_called()
            self.assertFalse(self.marker.exists())
            claim.unlink()
            self.refresh.side_effect = None
            self.tick(60)
            self.install.assert_called_once()

    def test_portal_claim_blocks_before_system_checks(self):
        claim = self.root / "display-claimed"
        claim.touch()
        with patch.dict(U["blocked"].__globals__, PORTAL=claim, subprocess=None):
            self.assertTrue(U["blocked"]())

    def test_daytime_schedule_applied_after_pending_manual_check(self):
        self.now = ts("2026-12-22T06:59")
        self.count = 1
        self.dark = False
        self.schedule = None
        self.saved["state.json"] = dict(count=1, decision=False, checked=ts("2026-12-21T10:22"),
                                        pendingSince=ts("2026-12-21T10:22"))
        self.assertTrue(self.tick()["attention"])
        self.schedule = ("07:00", "13:00")
        self.assertEqual(self.tick()["nextRun"], "2026-12-22 07:00")
        self.tick(60)  # Timer can precede the display worker at the sleep boundary.
        self.refresh.assert_not_called()
        self.install.assert_not_called()
        self.dark = True
        self.assertEqual(self.tick(60)["state"], "current")
        self.assertEqual(self.saved["state.json"]["window"], ts("2026-12-22T07:00"))
        self.assertNotIn("pendingSince", self.saved["state.json"])
        self.tick(120)
        self.now = ts("2026-12-22T13:00")
        self.dark = False
        self.assertEqual(self.tick()["nextRun"], "2026-12-23 07:00")
        self.schedule = None
        self.assertFalse(self.tick(300)["attention"])
        self.refresh.assert_called_once()
        self.install.assert_called_once()

    def test_auto_exactly_once_across_midnight(self):
        self.now -= 60
        self.assertEqual(self.tick()["nextRun"],"2026-12-18 19:30")
        self.refresh.assert_not_called()
        self.assertEqual(self.tick(60)["state"],"current")
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.tick(6*3600)["nextRun"],"2026-12-19 19:30")
        self.tick(6*3600)
        self.refresh.assert_called_once()
        self.install.assert_called_once()
        self.tick(12*3600)
        self.assertEqual(self.refresh.call_count,2)

    def test_no_schedule_prompts_and_checks_every_day(self):
        self.schedule = None
        out = self.tick()
        self.assertEqual((out["available"],out["attention"],out["state"]),(3,True,"pending"))
        self.tick(86399)
        self.refresh.assert_called_once()
        self.tick(1)
        self.assertEqual(self.refresh.call_count,2)
        self.install.assert_not_called()
        self.enqueue("now")
        self.assertEqual(self.tick()["state"],"current")
        self.install.assert_called_once()

    def test_due_and_reschedule_with_reboot(self):
        self.schedule = None
        self.tick()
        self.enqueue("schedule","2026-12-18T21:00")
        self.assertEqual(self.tick()["nextRun"],"2026-12-18 21:00")
        self.enqueue("schedule","2026-12-18T21:30")
        self.assertFalse(self.tick(5400)["attention"])
        self.install.assert_not_called()
        self.reboot = True
        out = self.tick(1800)
        self.assertEqual((out["rebootRequired"],out["attention"],out["state"]),(True,True,"reboot"))
        self.install.assert_called_once()
        self.reboot = False
        self.assertEqual(self.tick(45)["state"],"current")

    def test_explicit_schedule_supersedes_automatic(self):
        self.enqueue("schedule","2026-12-19T10:00")
        self.assertEqual(self.tick()["state"], "scheduled")
        self.tick(500)
        self.install.assert_not_called()
        self.now = ts("2026-12-19T10:00")
        self.tick()
        self.install.assert_called_once()

    def test_check_now_does_not_install(self):
        self.enqueue("check")
        self.assertEqual(self.tick()["state"],"pending")
        self.install.assert_not_called()

    def test_missed_window_is_not_replayed(self):
        self.enqueue("schedule","2026-12-18T21:00")
        out = self.tick(7200)
        self.assertTrue(out["attention"])
        self.assertEqual(out["state"],"review")
        self.tick(60)
        self.install.assert_not_called()

    def test_wake_during_refresh_defers_install(self):
        self.refresh.side_effect = lambda:setattr(self,"dark",False)
        self.tick()
        self.tick(60)
        self.install.assert_not_called()
        self.dark = True
        self.refresh.side_effect = None
        self.tick(60)
        self.install.assert_called_once()

    def test_busy_machine_and_stale_manual_request(self):
        self.busy = True
        self.enqueue("now")
        self.tick()
        self.busy=False
        self.tick(960)
        self.install.assert_not_called()

    def test_failed_refresh_ignores_cached_upgrades_and_retries(self):
        self.refresh.side_effect = RuntimeError("bad metadata")
        out = self.tick()
        self.assertEqual((out["state"],out["attention"],out["lastCheck"]),("error", True, ""))
        self.tick(899)
        self.refresh.assert_called_once()
        self.install.assert_not_called()
        self.refresh.side_effect = None
        self.tick(1)
        self.install.assert_called_once()

    def test_failed_install_releases_marker_and_requires_decision(self):
        self.install.side_effect = RuntimeError("package refused")
        self.assertEqual(self.tick()["state"],"error")
        self.assertFalse(self.marker.exists())
        self.tick(1800)
        self.install.assert_called_once()

    def test_previous_crash_and_held_packages(self):
        self.saved["state.json"] = {"active":"installing"}
        self.assertEqual(self.tick()["state"],"error")
        self.install.assert_not_called()
        self.count=self.held=2
        self.enqueue("now")
        out=self.tick()
        self.assertEqual((out["state"],out["attention"]),("review",True))
        self.install.assert_not_called()

    def test_no_schedule_no_fixes_stays_quiet(self):
        self.schedule = None
        self.count = 0
        self.assertFalse(self.tick()["attention"])
        self.install.assert_not_called()

    def test_manual_check_preserves_already_scheduled_time(self):
        self.enqueue("schedule","2026-12-19T10:00")
        self.enqueue("check")
        self.assertEqual(self.tick()["nextRun"],"2026-12-19 10:00")
        self.install.assert_not_called()


    def test_late_boot_recovery_has_no_unexpected_install(self):
        self.saved["state.json"] = {"active":"check"}
        self.assertTrue(self.tick()["attention"])
        self.count=0
        self.enqueue("check")
        self.assertEqual(self.tick()["state"],"current")
        self.install.assert_not_called()

    def test_clock_correction_does_not_delay_checks(self):
        self.schedule=None
        self.saved["state.json"]={"checked":self.now+86400*120}
        self.assertEqual(self.tick()["state"],"review")
        self.install.assert_not_called()
        self.refresh.assert_called_once()

    def test_busy_at_wake_margin_skips_install(self):
        self.now=ts("2026-12-19T07:09")
        self.refresh.side_effect=lambda:setattr(self,"now",self.now+65)
        self.tick()
        self.install.assert_not_called()

    def test_mixed_held_and_installable(self):
        self.held=1
        out=self.tick()
        self.install.assert_called_once()
        self.assertEqual((out["state"],out["available"],out["attention"]),("review",1,True))


class Upstream(unittest.TestCase):
    def setUp(self):
        self.gate=runpy.run_path(str(BASE.parent/"upstream_security.py"))
        self.now=datetime.now(timezone.utc)
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        base="c4aa43be"+"a"*32
        head="b"*40
        self.frame=dict(base=base,head=head,release_sha=head,commits_ahead=42,advisories=[],
                        possible_security_changes=[],
                        comparison=f"https://github.com/FrameOS/frameos/compare/{base}...{head}")
        self.lib=dict(source="https://security-tracker.debian.org/tracker/source-package/libheif",
                      versions={"trixie":"1.0","trixie (security)":json.loads((BASE.parent/"heif-components.json").read_bytes())["version"]},
                      open_for_trixie=[])
        self.write("frameos",self.frame)
        self.write("libheif",self.lib)
        self.vendor = {key: "a" * 64 for key in self.gate["VEX_URLS"]}
        self.write("vex", self.vendor)
        refs=self.gate["browser_pins"]()
        self.firefox={name: dict(source=self.gate["TRACKER_ROOT"]+source,
                                versions={"trixie":refs[name]}, open_for_trixie=[],
                                security_announcements=["DSA-1234-1"])
                      for name,source in self.gate["FIREFOX"].items()}
        self.write("firefox",self.firefox)

    def write(self,name,info,age=0):
        body=dict(source=name,collected_utc=(self.now-timedelta(hours=age)).isoformat(),summary=info)
        (self.folder/(name+".json")).write_text(json.dumps(dict(evidence=body,sha256=self.gate["digest"](body))))

    def check(self):
        return self.gate["evaluate"](self.folder,self.now)

    def test_vex_evidence_required_current_and_complete(self):
        (self.folder/"vex.json").unlink()
        with self.assertRaises(ValueError):
            self.check()
        for info, age in ((self.vendor, 27), ({}, 0), (dict.fromkeys(self.vendor, "invalid"), 0)):
            self.write("vex", info, age)
            with self.assertRaises(ValueError):
                self.check()

    def test_review_bound_to_image(self):
        result=self.check()
        self.gate["review"](result,self.folder,"d"*64)
        receipt=json.loads((self.folder/"upstream-review.json").read_bytes())
        self.assertEqual(receipt["image_sha256"],"d"*64)
        self.assertEqual(receipt["evidence"]["frameos"],self.frame)
        self.assertEqual(receipt["evidence"]["firefox"],self.firefox)
        self.assertEqual(receipt["evidence"]["vex"], self.vendor)

    def test_browser_gate_fails_on_stale_foreign_incomplete_and_updated_records(self):
        for binary in self.firefox:
            self.write("firefox",self.firefox,27)
            with self.assertRaises(ValueError):self.check()
            missing=copy.deepcopy(self.firefox)
            del missing[binary]
            self.write("firefox",missing)
            with self.assertRaises(ValueError):self.check()
            for bad in (dict(source=self.lib["source"]), dict(versions={"trixie":"invalid string"}),
                        dict(versions={"trixie":"1","trixie (security)":"2"})):
                self.write("firefox",{**self.firefox,binary:{**self.firefox[binary],**bad}})
                with self.assertRaises(ValueError):self.check()

    def test_browser_runtime_inventory_matches_host(self):
        self.assertEqual(set(self.gate["browser_pins"]()),set(D["BROWSER_PACKAGES"]))

    def test_reject_old_corrupt_and_future_evidence(self):
        for age in (27,-2):
            self.write("frameos",self.frame,age)
            with self.assertRaises(ValueError):self.check()
        self.write("frameos",self.frame)
        file=self.folder/"frameos.json"
        file.write_text(file.read_text().replace("42,", "99,"))
        with self.assertRaises(ValueError):self.check()
        file.unlink()
        with self.assertRaises(ValueError):self.check()

    def test_different_decoder_or_frameos(self):
        self.write("frameos",{**self.frame,"base":"9"*40})
        with self.assertRaises(ValueError):self.check()
        self.write("frameos",self.frame)
        self.lib["versions"]["trixie (security)"]="1.0"
        self.write("libheif",self.lib)
        with self.assertRaises(ValueError):self.check()


class Packaging(unittest.TestCase):
    def test_complete_staging_and_reject_drift(self):
        stage = runpy.run_path(str(BASE/"stage.py"))
        files = {path: stage["payload"]()[name] for name, path in stage["FILES"].items()}
        def read(path):
            return files.get(path,b"def trusted_file( /var/lib/steveos-ssmp/display_schedule.json\n"
                             b"ExecStart=/usr/bin/python3 -I -B /usr/local/libexec/steve-system-broker.py")
        stage["check"](read)
        files["etc/apt/apt.conf.d/99caribou-periodic"] = b""
        with self.assertRaises(ValueError):
            stage["check"](read)

    def test_apt_origin_and_blacklist(self):
        good = dict(origin="Debian", codename="trixie-security", label="Debian-Security",
                    component="main", site="deb.debian.org")
        self.assertTrue(D["approved"](SimpleNamespace(**good)))
        for key in good:
            self.assertFalse(D["approved"](SimpleNamespace(**{**good,key:"different"})))
        policy = (BASE/"security.conf").read_text()
        for name in ("ORIGIN","HOLD"):
            self.assertIn(D[name],policy)
        self.assertIn("Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg",
                      (BASE/"security.sources").read_text())

    def test_authentic_browser_updates_and_holds(self):
        origin=SimpleNamespace(trusted=True,origin="Debian",codename="trixie-security",
                               label="Debian-Security",component="main",site="deb.debian.org",architecture="arm64")
        packages=[SimpleNamespace(name=name,is_installed=True,installed=SimpleNamespace(version="1"),
                                  candidate=SimpleNamespace(version="2",origins=[origin]),
                                  _pkg=SimpleNamespace(selected_state=0)) for name in D["BROWSER_PACKAGES"]]
        class Cache(list):
            broken_count=0
            _cache=SimpleNamespace(file_list=[origin])
            close=Mock()
        apt=SimpleNamespace(Cache=lambda **kw:Cache(packages))
        apt_pkg=SimpleNamespace(config=SimpleNamespace(value_list=lambda k:[D["HOLD"]]),
                                version_compare=lambda a,b:int(a)-int(b),SELSTATE_HOLD=2)
        with patch.dict(D["inventory"].__globals__,verify=lambda:(apt,apt_pkg)), patch("builtins.print"):
            self.assertEqual(D["inventory"](),(3,0))
            packages[0]._pkg.selected_state=2
            self.assertEqual(D["inventory"](),(3,1))
            packages[1].installed.version="2"
            self.assertEqual(D["inventory"](),(2,1))
            origin.trusted=False
            with self.assertRaises(RuntimeError):D["inventory"]()
            self.assertEqual(Cache.close.call_count,4)

    def test_only_expected_apt_commands(self):
        commands = []
        with tempfile.TemporaryDirectory() as d, patch.dict(D["verify"].__globals__, verify=lambda:None,
                LISTS=Path(d), subprocess=SimpleNamespace(DEVNULL=None,run=lambda args,**kw:commands.append(args)),
                shutil=SimpleNamespace(disk_usage=lambda p:SimpleNamespace(free=2*1024**3))):
            D["refresh"]()
            D["install"]()
        self.assertEqual(commands[0],["/usr/bin/apt-get","--error-on=any","-q","update"])
        self.assertEqual(commands[1][-2:],["/usr/bin/unattended-upgrade","--minimal-upgrade-steps"])
        self.assertIn("--what=shutdown:sleep", commands[1])


if __name__ == "__main__":
    unittest.main()
