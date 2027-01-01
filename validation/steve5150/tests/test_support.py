import json
import os
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from steve5150 import support
import test_app as app_tests


class SupportParsingTests(unittest.TestCase):
    def test_orange_pi_reports_provisioned_slideshow_and_build(self):
        with tempfile.TemporaryDirectory() as folder:
            frame = Path(folder) / "frame.json"
            manifest = frame.with_name("BUILD.json")
            manifest.write_text(json.dumps({"frameosVersion": "2026.9.23-steve-opi-setup-hid", "detail": "private"}))
            environment = {"STEVE5150_FRAMEOS_UNIT": "steveos-frameos-smoke.service",
                           "STEVE5150_FRAMEOS_FRAME_JSON": str(frame)}
            with patch.dict(os.environ, environment), patch.object(support, "command", return_value="active\n") as commands, \
                    patch.object(support, "internet_status", return_value="online"):
                diagnostic = support.diagnostics()
            self.assertEqual(commands.call_args_list[0].args[0][2], "steveos-frameos-smoke.service")
            self.assertEqual(diagnostic["services"]["slideshow"], "active")
            self.assertEqual(diagnostic["build"], "2026.9.23-steve-opi-setup-hid")
            self.assertNotIn("private", json.dumps(diagnostic))

    def test_missing_or_invalid_board_manifest_keeps_legacy_build_lookup(self):
        with tempfile.TemporaryDirectory() as folder:
            frame = Path(folder) / "frame.json"
            manifest = frame.with_name("BUILD.json")
            with patch.dict(os.environ, {"STEVE5150_FRAMEOS_FRAME_JSON": str(frame)}, clear=True), \
                    patch.object(Path, "resolve", return_value=Path("/srv/frameos/releases/frameos-old")), \
                    patch.object(support, "command", return_value="inactive\n") as commands, \
                    patch.object(support, "internet_status", return_value="unavailable"):
                self.assertEqual(support.diagnostics()["build"], "frameos-old")
                self.assertEqual(commands.call_args_list[0].args[0][2], "frameos.service")
                manifest.write_text(json.dumps({"frameosVersion": "private\n"}))
                self.assertEqual(support.frameos_build(), "frameos-old")

    def test_networkmanager_signal_does_not_request_network_names_or_rescan(self):
        def command(args):
            if args[0] == 'systemctl': return 'active\n'
            if args[-1] == 'device': return 'wifi:connected\nwifi:unmanaged\n'
            self.assertIn('--rescan',args)
            self.assertEqual(args[-1],'no')
            self.assertIn('IN-USE,SIGNAL',args)
            return '*:69\n:20\n'
        with patch.object(support,'command',side_effect=command),patch.object(support,'internet_status',return_value='online'):
            wifi=support.diagnostics()['wifi']
        self.assertEqual(wifi['state'],'connected')
        self.assertEqual(wifi['signalPercent'],69)
    def test_weather_timestamp_rejects_invalid_future_and_location_data(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "weather.json"
            cache.write_text(json.dumps({"fetchedAt":"2026-01-01T12:00:00Z", "location":"private", "token":"secret"}))
            self.assertEqual(support.last_weather_update(cache), "2026-01-01T12:00:00+00:00")
            for value in ("2099-01-01T00:00:00Z", "2026-01-01T12:00:00", "secret", None):
                cache.write_text(json.dumps({"fetchedAt":value}))
                self.assertIsNone(support.last_weather_update(cache))
            cache.write_text("x" * 65537)
            self.assertIsNone(support.last_weather_update(cache))
            cache.write_text("not-json")
            self.assertIsNone(support.last_weather_update(cache))
    def test_only_current_device_fields_are_returned(self):
        raw = {"BackendState": "Running", "TailscaleIPs": ["100.70.1.2"],
               "AuthURL": "secret-login-url", "Peer": {"private-peer": "secret"},
               "Self": {"HostName": "family-frame", "LastSeen": "2026-10-20T12:00:00Z"}}
        with patch.object(support.shutil, "which", return_value="tailscale"), patch.object(support, "command", return_value=json.dumps(raw)):
            result = support.remote_status()
        self.assertTrue(result["connected"])
        self.assertEqual(result["addresses"], ["100.70.1.2"])
        self.assertNotIn("secret", json.dumps(result))
        self.assertNotIn("private-peer", json.dumps(result))

    def test_malformed_daemon_output_is_unavailable(self):
        with patch.object(support.shutil, "which", return_value="tailscale"), patch.object(support, "command", return_value="not-json secret"):
            result = support.remote_status()
        self.assertEqual(result["state"], "unavailable")
        self.assertNotIn("secret", json.dumps(result))


class SupportRoutesTests(unittest.TestCase):
    setUp = app_tests.Steve5150AppTests.setUp
    tearDown = app_tests.Steve5150AppTests.tearDown
    origin_headers = app_tests.Steve5150AppTests.origin_headers
    authenticate_test_client = app_tests.Steve5150AppTests.authenticate_test_client
    def test_support_requires_authentication(self):
        self.assertEqual(self.client.get("/api/support").status_code, 401)
        self.assertEqual(self.client.post("/api/support/bundle", headers=self.origin_headers()).status_code, 401)

    def test_support_bundle_rejects_cross_origin(self):
        self.authenticate_test_client()
        self.assertEqual(self.client.post("/api/support/bundle", headers={"Origin": "https://evil.example"}).status_code, 403)

    def test_bundle_excludes_identity_and_unknown_fields(self):
        self.authenticate_test_client()
        diagnostic = {"checkedAt": "2026-10-20T12:00:00Z", "internet": "online", "wifi": {"state": "connected", "signalDbm": -55, "ssid":"secret-wifi"},
                      "services": {"slideshow": "active", "rawLog":"secret-service"}, "build": "test", "uptimeSeconds": 100, "rawLog": "secret"}
        remote = {"installed": True, "connected": True, "state": "connected", "deviceName": "private-name", "addresses": ["100.70.1.2"], "AuthURL": "secret"}
        with patch.object(support, "diagnostics", return_value=diagnostic), patch.object(support, "remote_status", return_value=remote):
            result = self.client.post("/api/support/bundle", headers=self.origin_headers())
        self.assertEqual(result.status_code, 200)
        self.assertIn('attachment;', result.headers["Content-Disposition"])
        for text in ("secret", "private-name", "100.70.1.2", "rawLog", "AuthURL"):
            self.assertNotIn(text, result.text)

    def test_expanded_bundle_limits_events_and_never_reads_secret_columns(self):
        from steve5150 import db
        from steve5150 import support_bundle
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder)/"support.sqlite3"
            db.init_db(database)
            with db.connect(database) as connection:
                for number in range(120):
                    connection.execute("INSERT INTO audit(timestamp,event,result,detail,source_ip,original_filename,credential_id) VALUES(?,?,?,?,?,?,?)",
                        (1700000000+number,'upload','success','secret-detail','secret-address','secret-photo','secret-credential'))
                connection.execute("INSERT INTO audit(timestamp,event,result) VALUES(?,?,?)",(1700000200,'secret-event','success'))
                connection.execute("INSERT INTO audit(timestamp,event,result) VALUES(?,?,?)",(1700000201,'upload','secret-result'))
            events=support_bundle.recent_events(database)
            self.assertEqual(len(events),100)
            self.assertEqual(events[0]['timestamp'],1700000119)
            self.assertNotIn('secret',json.dumps(events))
            self.assertTrue(all(set(event)=={'timestamp','event','result'} for event in events))
            missing=Path(folder)/'missing.sqlite3'
            self.assertIsNone(support_bundle.recent_events(missing))
            self.assertFalse(missing.exists())

    def test_configuration_only_contains_typed_presentation_settings(self):
        from steve5150 import support_bundle
        with tempfile.TemporaryDirectory() as folder:
            weather=Path(folder)/'weather.json';schedule=Path(folder)/'schedule.json';splash=Path(folder)/'splash.json'
            weather.write_text(json.dumps({'enabled':True,'corner':'lower-right','units':'celsius','location':{'token':'secret-location'},'password':'secret-password','clockFormat':'secret-format','clockEnabled':'secret-toggle'}))
            schedule.write_text(json.dumps({'enabled':True,'wakeTime':'07:30','sleepTime':'secret-time','timezone':'secret-location'}))
            splash.write_text(json.dumps({'enabled':False,'key':'secret-key'}))
            clean=support_bundle.configuration({'WEATHER_SETTINGS_FILE':weather,'DISPLAY_SCHEDULE_FILE':schedule,'STARTUP_SPLASH_FILE':splash})
            self.assertNotIn('secret',json.dumps(clean))
            self.assertEqual(clean['displaySchedule'],{'enabled':True,'wakeTime':'07:30'})
            self.assertFalse(clean['startupSplashEnabled'])
