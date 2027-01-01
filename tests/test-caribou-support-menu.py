"""Focused regression tests for the native status and service menus."""

import json
from pathlib import Path
import runpy
import shutil
import subprocess
import unittest
from unittest.mock import patch
from urllib.error import HTTPError


MENU = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                         "image/orange-pi-4-pro/caribou-support-menu.py"))
STATUS = "/api/status"
SUPPORT = "/api/support"
SYSTEM = "/api/system-control"
EXPORT = "/internal/touch/support-export"
WIFI = "/internal/touch/wifi-strength"
READING = {"style": "bars", "mirror": False, "connected": True, "percent": 75}


class API:
    def __init__(self, replies):
        self.replies = replies
        self.calls = []

    def __call__(self, path, payload=None, *, timeout=None):
        if path == WIFI and timeout != 2:
            raise AssertionError("Signal reads and writes must have a short timeout")
        self.calls.append((path, payload))
        reply = self.replies[(path, payload is not None)]
        if isinstance(reply, Exception):
            raise reply
        return reply


class SupportMenuTest(unittest.TestCase):
    def open(self, section, api):
        return MENU["initial"](section, api)

    def tap(self, state, action, api):
        MENU["tap"](state, action, api)

    def view(self, state):
        return MENU["view"](state)

    def labels(self, state):
        return [row[2] for row in self.view(state)["lines"]]

    def find_button(self, state, action):
        return next(row for row in self.view(state)["buttons"] if row[5] == action)

    def storage(self, *volumes):
        api = API({(STATUS, False): {"drives": {"available": True, "drives": list(volumes)}}})
        state = self.open("status", api)
        self.tap(state, "tab-storage", api)
        return state, api

    def test_low_space_uses_exact_available_bytes_on_each_mounted_partition(self):
        volume = dict(driveId="mmcblk0", driveLabel="eMMC", partition="2", system=True,
                      state="mounted", totalBytes=100000, usedBytes=85000, freeBytes=15000)
        healthy = dict(volume, system=False, partition="1", totalBytes=1000000,
                       usedBytes=50000, freeBytes=950000, availableBytes=950000)
        for available in (10000, 9999, 0):
            state, _ = self.storage(healthy, dict(volume, availableBytes=available))
            chart = self.view(state)["driveSummary"]
            self.assertEqual(chart["percent"], 12.3)
            self.assertEqual(chart["warning"], "Low space on Partition 2 (system)")
            self.assertEqual(chart["lowRows"], [1])
            self.assertIn("available", self.labels(state)[1])
        for available in (10001, None, False, -1, "100", 100.0):
            state, _ = self.storage(dict(volume, availableBytes=available))
            self.assertNotIn("warning", self.view(state)["driveSummary"])
        for status in ("unmounted", "unavailable"):
            state, _ = self.storage(dict(volume, state=status, availableBytes=0))
            self.assertNotIn("warning", self.view(state)["driveSummary"])

    def test_low_space_warning_tracks_partition_pages_and_drives(self):
        partitions = [dict(driveId="mounted", driveLabel="Internal", partition=str(i),
                           state="mounted", totalBytes=100, usedBytes=99 if i > 5 else 20,
                           freeBytes=1 if i > 5 else 80, availableBytes=1 if i > 5 else 78)
                      for i in range(1, 8)]
        state, api = self.storage(*partitions, dict(partitions[0], driveId="other"))
        chart = self.view(state)["driveSummary"]
        self.assertEqual(chart["warning"], "Low space on Partition 6 and 1 more")
        self.assertEqual(chart["lowRows"], [])
        self.tap(state, "parts-next", api)
        self.assertEqual(self.view(state)["driveSummary"]["lowRows"], [0, 1])
        self.tap(state, "next", api)
        self.assertNotIn("warning", self.view(state)["driveSummary"])

    @unittest.skipUnless(shutil.which("node"), "Node required to run the FrameOS renderer")
    def test_storage_renderer_marks_free_arc_and_warns_even_when_full(self):
        profile = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"
        menu = runpy.run_path(str(profile / "build-touch-menu.py"))
        renderer = menu["SETTINGS_VIEW"]
        chart = renderer[renderer.index("  const drive=s.driveSummary;"):renderer.index('  if(s.step==="timezone")')]
        draw = menu["DRAW"].split("let visualPress;", 1)[0]
        for free in (0, 10, 11):
            state, _ = self.storage(dict(driveId="mmcblk0", driveLabel="eMMC", partition="2",
                                         system=True, state="mounted", totalBytes=100, usedBytes=100-free,
                                         freeBytes=free, availableBytes=free))
            script = (draw + "\nlet body=''; const s=" + json.dumps(self.view(state)) +
                      ";\n" + chart + "\nprocess.stdout.write(body);")
            svg = subprocess.check_output(["node", "-"], input=script, encoding="utf-8", timeout=10)
            self.assertIn('stroke="#ff850a"', svg)
            if free > 10:
                self.assertIn('stroke="#77a8d8"', svg)
                self.assertNotIn("#ff6464", svg)
            else:
                self.assertNotIn("#77a8d8", svg)
                self.assertIn('fill="#ff6464" text-anchor="start">Low space on Partition 2 (system)', svg)
                self.assertIn('r="89" fill="none" stroke="#ff6464"', svg)
                self.assertEqual(svg.count('stroke="#ff6464"'), 2 if free else 1)

    def test_status_tabs_show_bounded_derived_values_without_repeated_probes(self):
        data = {
            "photos": {"count": 3, "bytes": 2048},
            "storage": {"freeBytes": 4096},
            "network": {"available": True, "addresses": [
                {"label": "Ethernet", "address": f"10.0.0.{index}"} for index in range(40)]},
            "drives": {"drives": [
                {"state": "mounted", "label": "Onboard", "driveId": "mmcblk1", "driveLabel": "SD card",
                 "partition": "1", "system": True, "driveBytes": 8000,
                 "usedBytes": 1024, "freeBytes": 4096, "totalBytes": 5120},
                {"state": "unmounted", "label": "Recovery partition", "driveId": "mmcblk1",
                 "driveLabel": "SD card", "partition": "2", "deviceBytes": 2048},
                {"state": "unmounted", "label": "External", "deviceBytes": 32 * 1024 ** 3},
            ]},
            "backups": {"available": True, "timerActive": False, "count": 2, "bytes": 8192, "retainedLimit": 7},
            "display": {"ready": True, "applied": True, "screenAwake": False, "timezone": "UTC"},
            "frameos": {"available": True, "sceneName": "Slideshow", "slideshowInterval": 120},
            "uploader": {"available": True},
            "lastUploadAt": 1796600000,
            "uptimeSeconds": 3660,
        }
        api = API({(STATUS, False): data, (WIFI, False): READING})
        state = self.open("status", api)
        self.assertIn("Current screen: Slideshow", self.labels(state))
        self.assertIn("Screen power: Off", self.labels(state))
        self.assertIn("Slideshow interval: 2 min", self.labels(state))
        self.assertIn("Uptime: 1h 1m", self.labels(state))
        self.assertIn("Last upload: 2026-12-06 23:33", self.labels(state))

        self.tap(state, "tab-network", api)
        self.assertIn("Ethernet: 10.0.0.0", self.labels(state))
        self.assertTrue(self.find_button(state, "previous")[7])
        for _ in range(5):
            self.tap(state, "next", api)
        self.assertEqual(self.labels(state)[-1], "Ethernet: 10.0.0.23")
        self.assertTrue(self.find_button(state, "next")[7])
        self.tap(state, "previous", api)
        self.assertEqual(self.labels(state)[0], "Ethernet: 10.0.0.12")

        self.tap(state, "tab-storage", api)
        self.assertIn("Partition 1 (system): 1.0 KiB used / 4.0 KiB free", self.labels(state))
        self.assertIn("Partition 2: 2.0 KiB / Not mounted", self.labels(state))
        self.assertEqual(self.view(state)["driveSummary"]["percent"], 20)
        self.assertIn("Drive 1 of 2", self.view(state)["description"])
        self.tap(state, "next", api)
        self.assertEqual(self.view(state)["driveSummary"]["label"], "External")
        self.assertIsNone(self.view(state)["driveSummary"]["percent"])
        self.assertTrue(self.find_button(state, "next")[7])
        self.tap(state, "tab-backups", api)
        self.assertIn("Next backup: Not scheduled", self.labels(state))
        self.assertIn("Backup collection: 2 bundles · 8.0 KiB · Keeps newest 7", self.labels(state))
        # Enter, three valid advances, one previous. Paging must never rebuild
        # the full inventory. The signal endpoint serves a five-second cache.
        self.assertEqual(api.calls, [(STATUS, None)] + [(WIFI, None)] * 5)

    def test_network_only_poll_preserves_page_and_bounds_addresses(self):
        address = "abcd:1234:1111:2222:3333:4444:5555:ffff"
        addresses = [{"label": "Long network interface", "address": address}] * 9
        api = API({(STATUS, False): {"network": {"available": True, "addresses": addresses}},
                   (WIFI, False): dict(READING, extra="do not retain")})
        state = self.open("status", api)
        MENU["poll"](state, api)
        self.assertNotIn("wifiStrength", self.view(state))
        self.tap(state, "tab-network", api)
        self.assertEqual(self.view(state)["wifiStrength"], READING)
        self.assertNotIn("do not retain", str(state))
        api.replies[WIFI, False] = dict(READING, percent=0)
        self.tap(state, "next", api)
        self.assertEqual(self.view(state)["wifiStrength"]["percent"], 0)
        MENU["poll"](state, api)
        self.assertEqual(self.view(state)["wifiStrength"]["percent"], 0)
        self.assertEqual(api.calls, [(STATUS, None)] + [(WIFI, None)] * 3)
        api.replies[WIFI, False] = dict(READING, percent=100)
        self.tap(state, "refresh", api)
        page = self.view(state)
        self.assertEqual(page["wifiStrength"]["percent"], 100)
        self.assertEqual(state["page"], 1)
        self.assertEqual(len(page["lines"]), 3)
        for x, _, text, width in page["lines"]:
            self.assertIn(address, text)
            self.assertLessEqual(x + width, 640)
        api.replies[STATUS, False] = {"network": {"available": True, "addresses": [
            {"label": "Wi-Fi", "address": "192.0.2.1"}]}}
        self.tap(state, "refresh", api)
        self.assertEqual(state["page"], 0)
        self.assertEqual(self.labels(state), ["Wi-Fi: 192.0.2.1"])
        self.tap(state, "tab-storage", api)
        MENU["poll"](state, api)
        self.tap(state, "wifi-mirror", api)
        self.assertNotIn("wifiStrength", self.view(state))
        self.assertEqual(api.calls, [(STATUS, None)] + [(WIFI, None)] * 3 +
                         [(STATUS, None), (WIFI, None)] * 2)

    def test_network_changes_one_setting_at_a_time_and_confirms_before_selecting(self):
        api = API({(STATUS, False): {}, (WIFI, False): READING})
        state = self.open("status", api)
        self.tap(state, "tab-network", api)
        self.tap(state, "wifi-bars", api)
        self.assertEqual(api.calls, [(STATUS, None), (WIFI, None), (WIFI, None)])
        for action, style, mirror in (("wifi-percent", "percent", False), ("wifi-mirror", "percent", True),
                                      ("wifi-bar", "bar", True), ("wifi-bars", "bars", True),
                                      ("wifi-mirror", "bars", False)):
            api.replies[WIFI, True] = dict(READING, style=style, mirror=mirror)
            self.tap(state, action, api)
            self.assertEqual(api.calls[-1], (WIFI, {"style": style, "mirror": mirror}))
            api.replies[WIFI, False] = api.replies[WIFI, True]
            self.assertTrue(self.find_button(state, "wifi-" + style)[6])
            toggle = self.find_button(state, "wifi-mirror")
            self.assertEqual(toggle[6], mirror)
            self.assertTrue(toggle[4].endswith("On" if mirror else "Off"))
        for response in (OSError(), READING):
            api.replies[WIFI, True] = response
            self.tap(state, "wifi-mirror", api)
            self.assertFalse(self.view(state)["wifiStrength"]["mirror"])
            self.assertIn("Could not confirm", self.view(state)["message"])

    def test_stale_page_does_not_overwrite_the_other_wifi_preference(self):
        api = API({(STATUS, False): {}, (WIFI, False): READING})
        state = self.open("status", api)
        self.tap(state, "tab-network", api)
        api.replies[WIFI, False] = dict(READING, mirror=True)
        api.replies[WIFI, True] = dict(READING, mirror=True, style="percent")
        self.tap(state, "wifi-percent", api)
        self.assertEqual(api.calls[-1], (WIFI, {"style": "percent", "mirror": True}))
        api.replies[WIFI, False] = TimeoutError()
        self.tap(state, "wifi-mirror", api)
        self.assertEqual(api.calls[-1], (WIFI, None))
        sample = self.view(state)["wifiStrength"]
        self.assertTrue(sample["mirror"])
        self.assertEqual(sample["style"], "percent")
        self.assertIsNone(sample["percent"])

    def test_network_drops_stale_and_invalid_readings_and_recovers(self):
        api = API({(STATUS, False): {}, (WIFI, False): READING})
        state = self.open("status", api)
        self.tap(state, "tab-network", api)
        for response in (dict(READING, percent=-1), dict(READING, percent=True), dict(READING, percent=101),
                         dict(READING, connected=False), dict(READING, connected=None),
                         dict(READING, style=[]), dict(READING, mirror=1), TimeoutError()):
            api.replies[WIFI, False] = response
            MENU["poll"](state, api)
            self.assertIsNone(self.view(state)["wifiStrength"]["percent"])
        self.tap(state, "wifi-mirror", api)
        self.assertIn("unavailable", self.view(state)["message"])
        self.assertTrue(all(payload is None for _, payload in api.calls))
        api.replies[WIFI, False] = dict(READING, style="bar", mirror=True)
        self.tap(state, "refresh", api)
        self.assertEqual(self.view(state)["wifiStrength"], api.replies[WIFI, False])

    def test_status_remains_open_if_the_api_is_unavailable(self):
        api = API({(STATUS, False): OSError("connection refused")})
        state = self.open("status", api)
        self.assertEqual(state["step"], "status")
        self.assertEqual(self.view(state)["message"], "Could not refresh. Try again.")
        api.replies[STATUS, False] = {}
        self.tap(state, "refresh", api)
        self.assertEqual(self.view(state)["message"], "")
        self.assertIn("FrameOS: Unavailable", self.labels(state))

    def test_support_exports_only_through_local_report_action(self):
        api = API({
            (SUPPORT, False): {
                "remoteSupport": {"secret": "do not retain"},
                "diagnostics": {
                    "internet": "portal-or-limited",
                    "wifi": {"signalDbm": -55},
                    "services": {"slideshow": "active", "uploader": "inactive"},
                    "build": "FrameOS-verified",
                },
            },
            (EXPORT, True): {"filename": "caribou-support.json"},
        })
        state = self.open("support", api)
        self.assertIn("Internet: Limited · try Wi-Fi → Guest Sign-in", self.labels(state))
        self.assertIn("Wi-Fi signal: -55 dBm", self.labels(state))
        self.assertIn("Slideshow service: Running", self.labels(state))
        self.assertNotIn("do not retain", str(state))
        self.tap(state, "export", api)
        self.assertEqual(api.calls, [(SUPPORT, None), (EXPORT, {})])
        self.assertEqual(self.view(state)["message"], "Support report saved as caribou-support.json.")
        api.replies[EXPORT, True] = {"filename": "/root/internal/report.json"}
        self.tap(state, "export", api)
        self.assertEqual(self.view(state)["message"], "Could not save the support report. Try again.")

    def test_restart_uses_yes_no_and_existing_contract(self):
        api = API({
            (SYSTEM, False): {"ready": True, "actions": ["restart-frameos", "restart-uploader", "reboot"]},
            (SYSTEM, True): {"ok": True, "action": "restart-uploader"},
        })
        state = self.open("system", api)
        self.tap(state, "confirm", api)
        self.tap(state, "restart-uploader", api)
        self.assertEqual(api.calls, [(SYSTEM, None)])
        self.assertIn("Finish any uploads first.", self.view(state)["description"])
        self.tap(state, "cancel", api)
        self.assertEqual(api.calls, [(SYSTEM, None)])
        self.tap(state, "restart-uploader", api)
        self.tap(state, "confirm", api)
        self.assertEqual(api.calls, [
            (SYSTEM, None), (SYSTEM, None),
            (SYSTEM, {"action": "restart-uploader", "confirmation": "Restart Uploader"}),
        ])
        self.assertNotIn("confirmation", state)
        self.assertTrue(self.find_button(state, "restart-frameos")[7])
        self.assertIn("reconnect", self.view(state)["message"])

    def test_restart_rechecks_capability_and_shows_server_cooldown(self):
        api = API({
            (SYSTEM, False): {"ready": True, "actions": ["restart-frameos"]},
            (SYSTEM, True): HTTPError("http://127.0.0.1", 429, "cooldown", {}, None),
        })
        state = self.open("system", api)
        self.assertTrue(self.find_button(state, "restart-uploader")[7])
        self.tap(state, "restart-frameos", api)
        api.replies[SYSTEM, False] = {"ready": False, "actions": ["restart-frameos"]}
        self.tap(state, "confirm", api)
        self.assertEqual(api.calls, [(SYSTEM, None), (SYSTEM, None)])
        self.assertEqual(self.view(state)["message"], "That service restart is unavailable.")

        api.replies[SYSTEM, False] = {"ready": True, "actions": ["restart-frameos"]}
        self.tap(state, "refresh", api)
        self.tap(state, "restart-frameos", api)
        with patch.object(MENU["time"], "monotonic", return_value=100):
            self.tap(state, "confirm", api)
            self.assertEqual(api.calls[-1], (SYSTEM, {"action": "restart-frameos", "confirmation": "Restart"}))
            self.assertTrue(self.find_button(state, "restart-frameos")[7])
        with patch.object(MENU["time"], "monotonic", return_value=161):
            self.assertFalse(self.find_button(state, "restart-frameos")[7])

    def test_all_buttons_fit_without_overlapping(self):
        api = API({
            (STATUS, False): {"network": {"available": True, "addresses": [{"address": "::1"}] * 10}},
            (WIFI, False): READING,
            (SUPPORT, False): {},
            (SYSTEM, False): {"ready": True, "actions": ["restart-frameos"]},
        })
        states = [self.open(section, api) for section in ("status", "support", "system")]
        self.tap(states[0], "tab-network", api)
        confirm = self.open("system", api)
        self.tap(confirm, "restart-frameos", api)
        for state in [*states, confirm]:
            buttons = self.view(state)["buttons"]
            for index, (x, y, width, height, label, *_rest) in enumerate(buttons):
                self.assertTrue(0 <= x < x + width <= 1280, label)
                self.assertTrue(0 <= y < y + height <= 800, label)
                if state.get("tab") == "Network":
                    self.assertTrue(x + width <= 660 or y + height <= 340 or y >= 465, label)
                for px, py, pw, ph, previous, *_other in buttons[:index]:
                    self.assertTrue(x + width <= px or px + pw <= x or y + height <= py or py + ph <= y,
                                    (label, previous))


if __name__ == "__main__":
    unittest.main()
