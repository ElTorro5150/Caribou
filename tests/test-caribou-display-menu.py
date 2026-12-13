"""Verify the native frame drafts against their shared settings API contract."""

from pathlib import Path
import runpy
import unittest


PROFILE = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"
MENU = runpy.run_path(str(PROFILE / "caribou-display-menu.py"))


class SettingsApi:
    def __init__(self):
        self.slideshow = {"intervalSeconds": 300, "imageOrder": "random",
                          "allowedIntervals": list(MENU["INTERVAL_LABELS"])}
        self.schedule = {"enabled": False, "wakeTime": "07:30", "sleepTime": "19:30", "timezone": "America/Denver"}
        self.control = {"ready": True, "mode": "auto", "timezoneSupported": True}
        self.writes = []

    def __call__(self, path, payload=None):
        if payload is None:
            return {"/api/slideshow": self.slideshow, "/api/display-schedule": self.schedule,
                    "/api/display-control": self.control}[path].copy()
        self.writes.append((path, payload.copy()))
        if path == "/api/slideshow/preferences":
            self.slideshow.update(payload)
            return self.slideshow.copy()
        if path == "/api/display-schedule":
            self.schedule.update(payload)
            return self.schedule.copy()
        if path == "/api/display-control":
            self.control.update(payload)
            return payload
        raise AssertionError(f"Unexpected API request {path}")


class DisplayMenuTests(unittest.TestCase):
    def start(self, section):
        self.api = SettingsApi()
        self.state = MENU["initial"](section, self.api)

    def mark(self, action):
        return next(button for button in MENU["view"](self.state)["buttons"] if button[5] == action)

    def tap(self, action):
        MENU["tap"](self.state, action, self.api)

    def test_slideshow_save_sends_one_combined_request(self):
        self.start("slideshow")
        self.assertTrue(self.mark("interval-300")[6])
        self.assertEqual(sum(row[5].startswith("interval-") for row in MENU["view"](self.state)["buttons"]), 8)
        self.tap("interval-1800")
        self.tap("order-alphabetical")
        self.assertFalse(self.api.writes)
        self.tap("save-slideshow")
        self.assertEqual(self.api.writes, [("/api/slideshow/preferences", {"intervalSeconds": 1800, "imageOrder": "alphabetical"})])
        self.assertTrue(self.mark("order-alphabetical")[6])

    def test_schedule_keypad_saves_any_minute_and_toggles_independently(self):
        self.start("schedule")
        self.tap("schedule-enabled")
        self.tap("edit-wakeTime")
        self.tap("time-2")
        self.tap("time-9")
        self.assertEqual(self.state["digits"], "2")
        for digit in "359":
            self.tap("time-" + digit)
        self.tap("set-time")
        self.tap("edit-sleepTime")
        for digit in "0000":
            self.tap("time-" + digit)
        self.tap("set-time")
        self.assertFalse(self.api.writes)
        self.tap("save-schedule")
        self.assertEqual(self.api.writes, [("/api/display-schedule", {
            "enabled": True, "wakeTime": "23:59", "sleepTime": "00:00", "timezone": "America/Denver",
        })])

    def test_manual_controls_require_scheduler_and_supported_zone(self):
        self.start("schedule")
        self.api.control["timezoneSupported"] = False
        self.tap("refresh-display")
        self.assertTrue(self.mark("override-asleep")[7])
        self.tap("override-asleep")
        self.assertFalse(self.api.writes)
        self.tap("override-auto")
        self.assertEqual(self.api.writes, [("/api/display-control", {"mode": "auto"})])
        self.api.control["ready"] = False
        self.tap("refresh-display")
        self.assertTrue(self.mark("override-auto")[7])

    def test_web_changes_are_not_overwritten_by_an_older_draft(self):
        self.start("slideshow")
        self.tap("interval-15")
        self.api.slideshow["imageOrder"] = "alphabetical"
        self.tap("save-slideshow")
        self.assertFalse(self.api.writes)
        self.assertTrue(self.mark("order-alphabetical")[6])
        self.assertIn("changed", self.state["message"])

    def test_buttons_fit_and_do_not_overlap(self):
        for section in ("slideshow", "schedule", "keypad"):
            with self.subTest(section=section):
                self.start("schedule" if section == "keypad" else section)
                if section == "keypad":
                    self.tap("edit-wakeTime")
                buttons = MENU["view"](self.state)["buttons"]
                for i, (x, y, width, height, *_) in enumerate(buttons):
                    self.assertTrue(32 <= x < x + width <= 1248)
                    self.assertTrue(250 <= y < y + height < 760)
                    for left, top, other_width, other_height, *_ in buttons[:i]:
                        self.assertFalse(x < left + other_width and left < x + width
                                         and y < top + other_height and top < y + height)


if __name__ == "__main__":
    unittest.main()
