"""Exercise frame taps against the same preference file used by CSMP."""

import datetime as dt
import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
# Import before patch.dict(sys.modules) restores the module cache so the
# fixture raises the same HTTPError class as the runpy-loaded application.
from urllib.error import HTTPError


SOURCE = Path(__file__).resolve().parents[1]
PROFILE = SOURCE / "image/orange-pi-4-pro"
STORAGE = SOURCE / "steve5150/startup_splash.py"


class StartupTouchTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=SOURCE, prefix=".startup-touch-test-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        art = root / "art"
        previews = art / "touch-previews"
        previews.mkdir(parents=True)
        self.panel = root / "panel"
        self.prefs = self.panel / "startup_splash.json"
        self.draft = root / "draft.json"
        names = ("Midnight.png", "Concert.png", "Pirate.png")
        for name in names:
            (art / name).touch()
            (previews / (name + ".jpg")).write_bytes(b"\xff\xd8fixture\xff\xd9")
        (art / "catalog.json").write_text(json.dumps({
            "art": names, "default": names[0], "general": [names[1]], "defaultMode": "shuffle",
            "holidays": {"pirate_day": names[2]}, "holidayPools": {"pirate_day": [names[2]]},
        }), encoding="utf-8")
        user = SimpleNamespace(pw_uid=getattr(os, "getuid", lambda: 1000)(),
                               pw_gid=getattr(os, "getgid", lambda: 1000)())
        with patch.dict(sys.modules, {"pwd": SimpleNamespace(getpwnam=lambda _: user)}):
            self.request = runpy.run_path(str(PROFILE / "steveos-first-run.py"))["settings_request"]
        if not hasattr(os, "fchown"):
            owner = patch.object(os, "fchown", create=True)
            owner.start()
            self.addCleanup(owner.stop)
        sync = root / "calendar-sync.timer"
        sync.touch()
        self.request.__globals__.update(
            PENDING=root / "pending", SETTINGS_DRAFT=self.draft, SSMP=self.panel, CALENDAR_SYNC=sync,
            WEATHER=root / "weather.json", CALENDAR=SOURCE / "image/caribou-calendar.py", SPLASH_PREVIEWS=previews, SPLASH_STORAGE=STORAGE,
            SPLASH_CONTROLS=PROFILE / "caribou-touch-splash.py", BUILD_VERSION=root / "version",
            ZoneInfo=lambda _: dt.timezone.utc, available_timezones=lambda: {"UTC"},
        )
        self.storage = runpy.run_path(str(STORAGE))
        self.catalog = self.storage["artwork_catalog"](art)
        self.countries = root / "countries.tab"
        self.countries.write_text("US\tUnited States\nCA\tCanada\nGB\tUnited Kingdom\n", encoding="utf-8")

    def tap(self, page, label):
        x, y, w, h, _, _, disabled = next(row for row in page["buttons"] if row[4] == label)
        self.assertFalse(disabled)
        return self.request("settings-tap", (x + w // 2, y + h // 2))

    def open_startup(self):
        return self.tap(self.request("settings-open"), "Startup Screen")

    def test_frame_saves_into_the_csmp_preference_file(self):
        page = self.open_startup()
        self.assertEqual(page["previewName"], "Midnight.png")
        self.assertTrue(page["previewBase64"])
        page = self.tap(page, "Next")
        page = self.tap(page, "Use This Screen")
        self.assertFalse(self.prefs.exists())
        page = self.tap(self.tap(page, "Holiday"), "This holiday: On")
        page = self.tap(page, "Save")
        self.assertEqual(page["message"], "Saved for the next startup.")
        saved = self.storage["preferences"](self.prefs, self.catalog)
        self.assertEqual((saved["mode"], saved["fixed"]), ("fixed", "Concert.png"))
        self.assertEqual(saved["disabledHolidays"], ["pirate_day"])
        if os.name == "posix":
            self.assertEqual(self.prefs.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.prefs.stat().st_uid, os.getuid())
        self.assertEqual(self.tap(page, "Back to Settings")["step"], "settings")
        self.assertEqual(self.open_startup()["previewName"], "Concert.png")

    def test_frame_detects_newer_web_settings_and_discards_abandoned_edits(self):
        page = self.tap(self.open_startup(), "Startup screen: On")
        web = self.storage["preferences"](self.prefs, self.catalog)
        web.update(mode="fixed", fixed="Concert.png")
        self.storage["save"](self.prefs, web, self.catalog)
        page = self.tap(page, "Save")
        self.assertIn("Settings changed in CSMP", page["message"])
        self.assertEqual(page["previewName"], "Concert.png")
        page = self.tap(page, "Startup screen: On")
        self.tap(page, "Back to Settings")
        self.assertEqual(self.storage["preferences"](self.prefs, self.catalog), web)

    def test_native_photos_menu_dispatch_and_media_are_separate(self):
        preview = "data:image/jpeg;base64,/9j/2Q=="
        photo = {"name": "test.jpg", "bytes": 314, "modifiedNs": 0}

        def api(path, payload=None, *, parameters=None):
            self.assertIsNone(payload)
            if path == "/internal/touch/photos":
                return {"photos": [photo], "total": 1, "page": 0, "hasMore": False}
            if path == "/internal/touch/photo-preview":
                self.assertEqual(parameters, {"name": "test.jpg"})
                return {"preview": preview}
            self.assertEqual(path, "/api/status")
            return {"frameos": {"available": True}}

        support = PROFILE / "caribou-support-menu.py"
        self.request.__globals__.update(frame_settings_api=api, CONTROL_MENUS={
            "weather-clock": PROFILE / "caribou-weather-menu.py",
            "slideshow": PROFILE / "caribou-display-menu.py",
            "photos": PROFILE / "caribou-photos-menu.py",
            "status": support,
            "support": support,
            "system": support,
            "remote": PROFILE / "caribou-remote-menu.py",
        })
        self.assertEqual(self.request("settings-open-status")["step"], "status")
        csmp = self.request("settings-open-csmp")
        self.assertEqual(csmp["title"], "Caribou Settings Management Panel")
        self.assertEqual({item[4] for item in csmp["buttons"]}, {
            "Photos", "Slideshow", "Display Schedule", "Weather & Clock", "Startup Screen",
            "Status", "Support Diagnostics", "System Services", "Remote Photo Access", "Pair Device", "Power", "Calendar",
        })
        self.assertEqual(self.tap(self.tap(csmp, "Startup Screen"), "Back to CSMP")["step"], "csmp")
        builder = runpy.run_path(str(PROFILE / "build-touch-menu.py"))
        self.assertEqual(self.tap(csmp, "Calendar"), {"_scene": builder["CALENDAR_SCENE"]})
        self.assertEqual(self.request("settings-open-calendar")["step"], "calendar")
        self.assertEqual(self.request("settings-tap", (700, 440))["step"], "calendar")
        self.assertEqual(self.request("settings-tap", (1100, 56)), {"_scene": builder["SLIDESHOW"]})
        csmp = self.request("settings-open-csmp")
        photos = self.tap(csmp, "Photos")
        self.assertEqual(self.tap(photos, "Back to CSMP")["step"], "csmp")
        photos = self.tap(csmp, "Photos")
        photo_button = next(button for button in photos["buttons"] if "test" in button[4])
        selected = self.tap(photos, photo_button[4])
        self.assertTrue(selected["hasPanelImage"])
        self.assertNotIn("photoPreview", selected)
        self.assertEqual(self.request("settings-media"), {"data": preview})
        pairing = self.tap(selected, "Add Photos")
        self.assertEqual(pairing, {"_scene": builder["PAIRING"]})
        self.assertEqual(self.tap(self.request("settings-open-csmp"), "Power"),
                         {"_scene": builder["SHUTDOWN"]})

    def test_access_mode_requires_local_password_confirmation_and_hides_both_entries(self):
        marker = self.draft.parent / "home-access-mode"
        marker.touch()
        calls = []

        def frame_api(path, payload=None, *, timeout):
            self.assertEqual(path, "/internal/touch/access-mode")
            if payload is None:
                return {"configured": False, "home": False}
            calls.append(payload)
            return {"configured": True, "home": True}

        self.request.__globals__.update(ACCESS_ENABLED=marker, frame_settings_api=frame_api)
        page = self.request("settings-open-access")
        page = self.tap(page, "Open on Home Network")
        secret = "Fixture9"
        page = self.request("settings-access-key", keyboard={"text": secret})
        self.assertNotIn(secret, json.dumps(page))
        page = self.tap(page, "Confirm Password")
        self.assertNotIn(secret, json.dumps(page))
        self.assertEqual(calls, [])
        page = self.request("settings-access-key", keyboard={"text": secret})
        page = self.tap(page, "Save Access Mode")
        self.assertEqual(calls, [{"password": secret, "confirm": secret, "home": True}])
        self.assertEqual(page["message"], "Access mode saved.")
        self.assertNotIn(secret, self.draft.read_text(encoding="utf-8"))

    def test_access_reveal_is_local_and_scoped_to_the_current_entry(self):
        self.modern_frame()
        calls = []
        def frame_api(path, payload=None, *, timeout):
            if payload is not None:
                calls.append(payload)
            return {"configured": False, "home": False}
        self.request.__globals__.update(frame_settings_api=frame_api)
        page = self.request("settings-open-access")
        self.assertEqual(page["lines"][0][2], "Create Password:")
        self.assertFalse(page["accessVisible"])
        typed = "Test<9&>"  # synthetic entry, never sent to the API
        page = self.request("settings-access-key", keyboard={"text": typed})
        self.assertNotIn(typed, json.dumps(page))
        self.assertEqual(self.request("settings-access-view"), {})
        page = self.tap(page, "Show Password")
        self.assertTrue(page["accessVisible"])
        self.assertEqual(self.request("settings-access-view"), {"entry": typed})
        self.assertNotIn(typed, json.dumps(self.request("settings-status")))
        self.assertNotIn(typed, json.dumps(page))
        page = self.tap(page, "Backspace")
        self.assertEqual(self.request("settings-access-view"), {"entry": typed[:-1]})
        page = self.tap(page, "Hide Password")
        self.assertEqual(self.request("settings-access-view"), {})
        page = self.tap(self.tap(page, "1"), "Show Password")
        self.assertEqual(self.request("settings-access-view"), {"entry": typed[:-1]+"1"})
        page = self.tap(page, "Confirm Password")
        self.assertFalse(page["accessVisible"])
        self.assertEqual(page["lines"][0][2], "Repeat Password:")
        self.assertEqual(self.request("settings-access-view"), {})
        page = self.tap(page, "Show Password")
        self.assertEqual(self.request("settings-access-view"), {"entry": ""})
        page = self.tap(page, "7")
        self.assertEqual(self.request("settings-access-view"), {"entry": "7"})
        page = self.tap(page, "Clear")
        self.assertFalse(page["accessVisible"])
        self.assertEqual(self.request("settings-access-view"), {})
        self.tap(page, "Show Password")
        self.request("settings-access-key", keyboard={"key":"Escape"})
        self.assertFalse(self.draft.exists())
        self.assertEqual(self.request("settings-access-view"), {})
        self.assertFalse(calls)

    def test_configured_access_mode_rehides_on_save_or_exit(self):
        self.modern_frame()
        self.request.__globals__.update(frame_settings_api=lambda *a, **kw: {"configured": True, "home": True})
        page = self.request("settings-open-access")
        self.assertEqual(page["lines"][0][2], "Access Password:")
        page = self.tap(self.tap(page, "Show Password"), "5")
        page = self.tap(page, "Save Access Mode")
        self.assertFalse(page["accessVisible"])
        self.assertEqual(page["accessLength"], 0)
        page = self.tap(self.tap(page, "Show Password"), "7")
        self.request("settings-tap", (1100, 52))
        self.assertFalse(self.draft.exists())
        self.assertEqual(self.request("settings-access-view"), {})
        page = self.request("settings-open-access")
        self.assertFalse(page["accessVisible"])
        self.assertEqual(page["accessLength"], 0)

    def test_local_terminal_requires_a_second_tap(self):
        globals_ = self.request.__globals__
        globals_["TERMINAL_UNIT"] = self.draft.parent / "caribou-terminal.service"
        globals_["TERMINAL_UNIT"].touch()
        globals_["ACCESS_ENABLED"] = globals_["TERMINAL_UNIT"]
        with patch.object(globals_["subprocess"], "run") as start:
            page = self.tap(self.request("settings-open"), "Terminal")
            self.assertEqual(page["step"], "terminal")
            self.assertIn("exit",str(page["lines"]))
            page = self.tap(page, "Back to Settings")
            start.assert_not_called()
            self.tap(self.tap(page, "Terminal"), "Open Terminal")
            start.assert_called_once_with(["/usr/bin/systemctl", "--no-block", "start", "caribou-terminal.service"],
                                          check=True, timeout=4, capture_output=True)
        csmp = self.request("settings-open-csmp")
        self.assertNotIn("Terminal", str(csmp["buttons"]))

    def test_calendar_touch_keyboard_and_invalid_link(self):
        def reject_link(path, payload, *, timeout):
            self.assertEqual((path, payload["provider"], payload["url"]),
                             ("/internal/touch/calendar", "outlook", "Htt:P"))
            raise HTTPError("http://127.0.0.1:5151/internal/touch/calendar", 400, "Invalid URL", {}, None)

        self.request.__globals__["frame_settings_api"] = reject_link
        page = self.tap(self.request("settings-open-calendar"), "Connect Calendar")
        self.assertEqual(page["step"], "calendar-guide")
        self.assertTrue(page["stayOpen"])
        self.assertIn("https://caribou.local:5150/?open=calendar", str(page["lines"]))
        self.assertNotIn("calendarLink", page)
        page = self.tap(page, "Type on Frame")
        page = self.tap(page, "Outlook")
        page = self.tap(page, "ABC")
        page = self.tap(page, "H")
        page = self.tap(page, "abc")
        page = self.tap(self.tap(page, "t"), "t")
        page = self.tap(self.tap(page, "Symbols"), ":")
        page = self.tap(self.tap(page, "ABC"), "P")
        page = self.tap(page, "Save Calendar")
        self.assertEqual(page["step"], "calendar-connect")
        self.assertIn("selected provider", page["message"])
        self.assertIn("Link hidden (5 characters)", str(page["lines"]))
        self.assertNotIn("Htt:P", json.dumps(page))
        self.assertEqual(self.tap(page, "Back to Calendar")["step"], "calendar")
        self.assertNotIn("calendarLink", self.draft.read_text(encoding="utf-8"))

    def modern_frame(self):
        marker = self.draft.parent / "access-mode"
        marker.touch()
        menus = self.request.__globals__["CONTROL_MENUS"]
        menus.update({key: PROFILE / path.name for key, path in menus.items()})
        self.request.__globals__.update(ACCESS_ENABLED=marker, BACKUP_SERVICE=marker, RESTORE_SERVICE=marker,
                                        POINTER_SPEED=marker.with_name("speed"))

    def test_cowbell_is_private_and_only_fires_on_the_first_and_fifth_taps(self):
        self.modern_frame()
        g = self.request.__globals__
        unit, busy = self.draft.parent / "unit", self.draft.parent / "playing"
        unit.touch()
        g.update(BELL_PLAYER=unit, BELL_PLAYING=busy)
        self.tap(self.request("settings-open"), "About")

        def hit(t, x=1124):
            with patch.object(g["time"], "monotonic", return_value=t):
                page = self.request("settings-tap", (x, 590))
            self.assertEqual(page["step"], "about")
            self.assertNotIn("_bell", json.dumps(page))
            self.assertNotIn("bellCue", self.request("settings-status"))
            return page.get("bellCue")

        with patch.object(g["subprocess"], "run") as player:
            self.assertIsNone(hit(2, 1023))
            self.assertEqual([hit(i) for i in range(3, 8)], ["ring", None, None, None, "quote"])
            busy.mkdir()
            for i in range(6):
                self.assertIsNone(hit(8 + i / 5))
            busy.rmdir()
            # The first tap expires but the other four still count.
            self.assertEqual([hit(i) for i in (10, 11, 12, 13, 14.01, 14.2)], [None]*5 + ["quote"])
            self.assertEqual([call.args[0][-1] for call in player.call_args_list],
                             ["caribou-cowbell@" + cue + ".service" for cue in ("ring", "quote", "quote")])
            for i in range(4):
                self.assertIsNone(hit(16 + i / 5))
            home = self.tap(self.request("settings-status"), "Back to Settings")
            self.tap(home, "About")
            player.side_effect = OSError("audio unavailable")
            self.assertEqual(hit(17), "ring")
            self.request("settings-tap", (1100, 57))
            self.tap(self.request("settings-open"), "About")
            self.assertEqual(hit(18), "ring")

    def test_about_story_in_both_settings_layouts(self):
        for modern in (False, True):
            if modern:
                self.modern_frame()
            opened = self.tap(self.request("settings-open"), "About")
            self.assertEqual(opened["step"], "about")
            self.assertTrue(opened["stayOpen"])
            self.assertEqual(opened["title"], "Caribou?")
            self.assertEqual(self.request("settings-status")["story"], opened["story"])
            self.assertTrue(opened["story"][-1][2].endswith("more cowbell."))
            self.assertNotIn("story", json.loads(self.draft.read_bytes()))
            self.assertEqual([button[4] for button in opened["buttons"]], ["Back to Settings"])
            home = self.tap(opened, "Back to Settings")
            self.assertEqual(home["step"], "settings")
            self.assertFalse(home["stayOpen"])
            self.tap(home, "About")
            self.assertEqual(self.request("settings-tap", (1100, 57))["_scene"],
                             self.request.__globals__["MENU_SCENE"])
            self.assertFalse(self.draft.exists())

    def test_modern_menus_have_distinct_controls_and_nonoverlapping_touch_targets(self):
        self.modern_frame()
        settings = self.request("settings-open")
        csmp = self.request("settings-open-csmp")
        for page in (settings, csmp):
            self.assertTrue(page["organized"])
            self.assertFalse(page["stayOpen"])
            for index, (x, y, w, h, label, *_) in enumerate(page["buttons"]):
                self.assertTrue(32 <= x < x + w <= 1248 and 245 <= y < y + h <= 760, label)
                for l, t, width, height, other, *_ in page["buttons"][:index]:
                    self.assertTrue(x >= l + width or x + w <= l or y >= t + height or y + h <= t,
                                    (label, other))
        self.assertEqual({b[4] for b in settings["buttons"]}, {
            "Wi-Fi", "Time Zone", "Pointer Speed", "Support Diagnostics", "System Services",
            "About", "System Reset", "Full System Reset"})
        self.assertEqual({b[4] for b in csmp["buttons"]}, {
            "Photos", "Slideshow", "Display Schedule", "Weather & Clock", "Calendar", "Startup Screen",
            "Remote Photo Access", "Access Mode", "Back Up Now", "Restore Backup"})
        self.assertEqual(self.tap(self.request("settings-open"), "Wi-Fi")["_scene"],
                         self.request.__globals__["SETTINGS_WIFI"])

    def test_modern_protected_pages_and_editing_restore_normal_timeout_on_back(self):
        self.modern_frame()
        page = self.tap(self.request("settings-open"), "Time Zone")
        self.assertTrue(page["stayOpen"])
        page = self.tap(page, "More zones")
        self.assertEqual((page["step"], page["zonePage"]), ("timezone", 1))
        self.assertFalse(self.tap(page, "Back")["stayOpen"])
        page = self.request("settings-open-calendar")
        self.assertTrue(page["stayOpen"])
        self.assertTrue(self.tap(page, "Connect Calendar")["stayOpen"])
        page = self.tap(self.request("settings-open-csmp"), "Startup Screen")
        self.assertFalse(page["stayOpen"])
        self.assertTrue(self.tap(page, "Startup screen: On")["stayOpen"])
        page = self.request("settings-status")
        self.assertTrue(page["stayOpen"])
        self.assertFalse(self.tap(page, "Back to CSMP")["stayOpen"])
        self.request.__globals__["frame_settings_api"] = lambda path: {
            "allowedIntervals": [15, 30], "intervalSeconds": 30, "imageOrder": "alphabetical"}
        page = self.tap(self.request("settings-open-csmp"), "Slideshow")
        self.assertFalse(page["stayOpen"])
        page = self.tap(page, "15 seconds")
        self.assertTrue(page["stayOpen"])
        self.assertFalse(self.tap(page, "30 seconds")["stayOpen"])

    def test_pointer_speed_defaults_and_persists_without_reopening_the_frame(self):
        speed = self.draft.parent / "pointer" / "speed"
        speed.parent.mkdir()
        self.request.__globals__["POINTER_SPEED"] = speed

        def open_pointer():
            return self.tap(self.request("settings-open"), "Pointer Speed")

        self.assertEqual(open_pointer()["pointerGain"], 2)
        for half_step in (1.5, 2.5, 3.5, 4.5):
            label = f"{half_step}×"
            page = self.tap(open_pointer(), label)
            self.assertEqual(page["pointerGain"], half_step)
            self.assertEqual(speed.read_text(), str(half_step))
            self.assertTrue(next(row for row in page["buttons"] if row[4] == label)[5])
            self.assertEqual(open_pointer()["pointerGain"], half_step)
        for saved, expected in (("4", 4), ("4.0", 4), ("3.2", 2), ("9", 2)):
            speed.write_text(saved)
            self.assertEqual(open_pointer()["pointerGain"], expected)

    def test_weather_country_and_paged_location_flow_keeps_clock_edits(self):
        response = {"clock": {"enabled": True, "format": "12", "style": "digital", "corner": "upper-left",
                              "combined": False}, "enabled": False, "units": "fahrenheit", "corner": "lower-right",
                    "showLocation": True, "showSource": True, "location": "Fixture", "weather": None}
        post = []

        def api(path, payload=None, *, parameters=None):
            if path.endswith("/locations"):
                self.assertEqual(parameters, {"query": "to", "country": "CA"})
                return {"locations": [{"id": index + 1, "label": f"Toronto result {index + 1}"} for index in range(6)]}
            self.assertEqual(path, "/api/weather")
            if payload is not None:
                post.append(payload)
                if "locationId" in payload:
                    response.update(location="Toronto", enabled=True)
                if "clockStyle" in payload:
                    response["clock"]["style"] = payload["clockStyle"]
            return response

        self.request.__globals__.update(COUNTRY_NAMES=self.countries, frame_settings_api=api,
                                        CONTROL_MENUS={"weather-clock": PROFILE / "caribou-weather-menu.py",
                                                       "slideshow": PROFILE / "caribou-display-menu.py"})
        page = self.tap(self.request("settings-open"), "Weather & Clock")
        page = self.tap(self.tap(page, "Clock"), "Clock style: Digital")
        page = self.tap(self.tap(page, "Weather"), "Change Location")
        page = self.tap(page, "Country: US")
        page = self.tap(page, "Canada (CA)")
        page = self.tap(self.tap(page, "t"), "o")
        page = self.tap(page, "Search")
        page = self.tap(self.tap(page, "More Results"), "Toronto result 6")
        page = self.tap(page, "Save Location")
        page = self.tap(self.tap(page, "Clock"), "Save")
        self.assertEqual(post, [{"enabled": True, "locationId": 6, "locationQuery": "to"}, {"clockStyle": "analog"}])


if __name__ == "__main__":
    unittest.main()
