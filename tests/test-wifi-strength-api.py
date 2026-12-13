"""Offline Wi-Fi meter tests. No live radio, system bus or internet required."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from steve5150 import support
from steve5150.app import create_app


ROUTE = "/internal/touch/wifi-strength"
WEATHER = "/internal/weather"
LOCAL = "http://127.0.0.1:5151"
KEY = {"X-Caribou-Frame-Key": "fixture-key"}


class MeterTests(unittest.TestCase):
    def test_only_active_station_counts(self):
        values = {"State": 100, "Mode": 2, "ActiveAccessPoint": "/ap", "Strength": 89}

        def call(name, path, iface, method, args, expected, flags, timeout, cancellable):
            self.assertEqual(name, "org.freedesktop.NetworkManager")
            self.assertLessEqual(timeout, 100)
            if method == "GetDeviceByIpIface":
                self.assertEqual(args, ("wlan0",))
                value = "/device"
            else:
                self.assertEqual(method, "Get")
                key = args[1]
                self.assertEqual(path, "/ap" if key == "Strength" else "/device")
                value = values[key]
            return SimpleNamespace(unpack=lambda: (value,))

        bus = SimpleNamespace(call_sync=call)
        gio = SimpleNamespace(bus_get_sync=lambda *_: bus, BusType=SimpleNamespace(SYSTEM=1),
                              DBusCallFlags=SimpleNamespace(NO_AUTO_START=1))
        glib = SimpleNamespace(Variant=lambda _, args: args, Error=OSError)
        with patch.dict(sys.modules, {"gi.repository": SimpleNamespace(Gio=gio, GLib=glib)}), \
                patch.object(support.subprocess, "run", side_effect=AssertionError("unexpected command")):
            self.assertEqual(support._nm_signal(), (True, 89))
            for value in (0, 100, 101, -1, True, "99"):
                values["Strength"] = value
                self.assertEqual(support._nm_signal(), (True, value if value in (0, 100) else None))
            values.update(ActiveAccessPoint="/")
            self.assertEqual(support._nm_signal(), (True, None))
            values.update(Mode=3, ActiveAccessPoint="/ap", Strength=100)
            self.assertEqual(support._nm_signal(), (False, None))
            values.update(Mode=2, State=30)
            self.assertEqual(support._nm_signal(), (False, None))
            bus.call_sync = Mock(side_effect=OSError("radio missing"))
            self.assertEqual(support._nm_signal(), (None, None))

    def test_nmcli_fallback_never_scans_or_reads_names(self):
        with patch.dict(sys.modules, {"gi.repository": None}), patch.object(support.subprocess, "run") as run:
            for data, expected in ((b":98\n*:65\n", (True, 65)), (b":80\n", (False, None)),
                                   (b"*:255\n", (True, None)), (b"*:--\n", (True, None))):
                run.return_value.stdout = data
                self.assertEqual(support._nm_signal(), expected)
            self.assertEqual(run.call_args.args[0], ["/usr/bin/nmcli", "-t", "-f", "IN-USE,SIGNAL",
                                                     "device", "wifi", "list", "ifname", "wlan0", "--rescan", "no"])
            self.assertLessEqual(run.call_args.kwargs["timeout"], 0.5)
            run.side_effect = subprocess.TimeoutExpired("nmcli", 0.5)
            self.assertEqual(support._nm_signal(), (None, None))


class MeterApiTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        frame = root / "frame.json"
        frame.write_text(json.dumps({"frameAccessKey": "fixture-key"}))
        self.prefs = root / "wifi_strength.json"
        self.settings = root / "weather_settings.json"
        self.config = dict(TESTING=True, NATIVE_CONTROLS=True, FRAMEOS_FRAME_JSON=str(frame),
                           DATABASE=str(root / "state.sqlite3"), WEATHER_SETTINGS_FILE=str(self.settings),
                           WEATHER_CACHE_FILE=str(root / "weather_cache.json"))
        self.app = create_app(self.config)
        self.client = self.app.test_client()
        self.sample = self.enterContext(patch.object(support, "_nm_signal", return_value=(True, 73)))
        self.enterContext(patch.object(support, "wifi_strength", support.WifiStrength()))

    def test_reading_is_local_read_only_and_contains_no_identifiers(self):
        route = "/internal/wifi-strength"
        self.assertEqual(self.client.get(route, base_url=LOCAL).get_json(), {"connected": True, "percent": 73})
        self.assertEqual(self.client.post(route, base_url=LOCAL, json={"mirror": True}).status_code, 405)
        for base, headers, address in ((LOCAL, {}, "192.0.2.1"),
                                       ("https://caribou.local:5150", {}, "127.0.0.1"),
                                       (LOCAL, {"X-Forwarded-For": "10.0.0.4"}, "127.0.0.1"),
                                       (LOCAL, {"Forwarded": "for=10.0.0.4"}, "127.0.0.1"),
                                       (LOCAL, {"Sec-Fetch-Site": "cross-site"}, "127.0.0.1"),
                                       (LOCAL, {"Origin": "https://caribou.local:5150"}, "127.0.0.1")):
            self.assertEqual(self.client.get(route, base_url=base, headers=headers,
                                             environ_overrides={"REMOTE_ADDR": address}).status_code, 404)
        self.app.config["NATIVE_CONTROLS"] = False
        self.assertEqual(self.client.get(route, base_url=LOCAL).status_code, 404)
        self.assertFalse(self.prefs.exists())

    def test_native_only(self):
        for method in ("GET", "POST"):
            for base, headers, addr in ((LOCAL, {}, "127.0.0.1"), (LOCAL, KEY, "192.168.1.3"),
                                        (LOCAL, {"X-Caribou-Frame-Key": "bad"}, "127.0.0.1"),
                                        ("https://caribou.local:5150", KEY, "127.0.0.1"),
                                        (LOCAL, {**KEY, "X-Forwarded-For": "10.0.0.4"}, "127.0.0.1"),
                                        (LOCAL, {**KEY, "Origin": "https://caribou.local:5150"}, "127.0.0.1")):
                response = self.client.open(ROUTE, method=method, base_url=base, headers=headers,
                                            environ_overrides={"REMOTE_ADDR": addr}, json={"style": "bar", "mirror": True})
                self.assertEqual(response.status_code, 404)
        self.app.config["NATIVE_CONTROLS"] = False
        self.assertEqual(self.client.get(ROUTE, base_url=LOCAL, headers=KEY).status_code, 404)
        self.assertFalse(self.prefs.exists())
        self.sample.assert_not_called()

    def test_preferences_persist_and_only_mirror_by_request(self):
        self.assertNotIn("wifiStrength", self.client.get(WEATHER).get_json())
        self.sample.assert_not_called()
        self.assertEqual(self.client.get(ROUTE, base_url=LOCAL, headers=KEY).get_json(),
                         {"style": "bars", "mirror": False, "connected": True, "percent": 73})
        for style in ("bar", "percent", "bars"):
            prefs = {"style": style, "mirror": True}
            body = self.client.post(ROUTE, json=prefs, base_url=LOCAL, headers=KEY).get_json()
            self.assertEqual(body, {**prefs, "connected": True, "percent": 73})
            self.assertEqual(json.loads(self.prefs.read_bytes()), prefs)
            restarted = create_app(self.config).test_client()
            self.assertEqual(restarted.get(WEATHER).get_json()["wifiStrength"], body)
            with patch("steve5150.app.load_weather_settings", side_effect=OSError):
                fallback = restarted.get(WEATHER).get_json()
            self.assertFalse(fallback["enabled"])
            self.assertEqual(fallback["wifiStrength"], body)
        self.client.post(ROUTE, json={"style": "bars", "mirror": False}, base_url=LOCAL, headers=KEY)
        with patch.object(support, "wifi_strength", side_effect=AssertionError("mirror disabled")):
            self.assertNotIn("wifiStrength", self.client.get(WEATHER).get_json())

    def test_bad_settings_never_overwrite_valid_preferences(self):
        prefs = {"style": "bar", "mirror": False}
        self.prefs.write_text(json.dumps(prefs))
        for data in ([], {}, {"style": "bars"}, {"mirror": True}, {"style": "bad", "mirror": False},
                     {**prefs, "style": []}, {**prefs, "mirror": 1}, {**prefs, "percent": 73}):
            self.assertEqual(self.client.post(ROUTE, json=data, base_url=LOCAL, headers=KEY).status_code, 400)
        with patch("steve5150.app.display_control.atomic_json", side_effect=OSError):
            self.assertEqual(self.client.post(ROUTE, json=prefs, base_url=LOCAL, headers=KEY).status_code, 503)
        self.assertEqual(json.loads(self.prefs.read_bytes()), prefs)
        self.prefs.write_text("{")
        self.assertNotIn("wifiStrength", self.client.get(WEATHER).get_json())
        self.sample.assert_not_called()

    def test_five_second_cache_shared_including_missing_readings(self):
        self.prefs.write_text(json.dumps({"style": "percent", "mirror": True}))
        self.sample.side_effect = [(True, 67), (False, None), (None, None)]
        with patch.object(support, "time", SimpleNamespace(monotonic=Mock(side_effect=[10, 14.99, 15, 16, 20]))):
            self.assertEqual(self.client.get(ROUTE, base_url=LOCAL, headers=KEY).get_json()["percent"], 67)
            self.assertEqual(self.client.get(WEATHER).get_json()["wifiStrength"]["percent"], 67)
            self.assertIs(self.client.get(WEATHER).get_json()["wifiStrength"]["connected"], False)
            self.assertIsNone(self.client.get(ROUTE, base_url=LOCAL, headers=KEY).get_json()["percent"])
            self.assertIsNone(self.client.get(WEATHER).get_json()["wifiStrength"]["connected"])
        self.assertEqual(self.sample.call_count, 3)


if __name__ == "__main__":
    unittest.main()
