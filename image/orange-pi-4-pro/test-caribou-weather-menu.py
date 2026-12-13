"""Exercise the frame's Weather and Clock controls with a fake CSMP API."""

from pathlib import Path
import runpy
import unittest


MENU = runpy.run_path(str(Path(__file__).with_name("caribou-weather-menu.py")))


class FakeAPI:
    def __init__(self):
        self.calls = []
        self.location = "Fayetteville, AR"
        self.temperature = 68
        self.fail = False
        self.values = {"enabled": True, "hourlyForecastEnabled": True, "units": "fahrenheit", "corner": "lower-right",
                       "showLocation": True, "showSource": True, "clockEnabled": True,
                       "clockFormat": "12", "clockStyle": "digital", "clockCorner": "upper-left",
                       "combineWidgets": False}

    def __call__(self, path, payload=None):
        self.calls.append((path, payload))
        if self.fail:
            raise OSError("test failure")
        if path == "/api/weather" and payload is not None:
            self.values.update(payload)
        values = self.values
        return {**values, "location": self.location,
                "weather": {"temperatureF": self.temperature, "description": "Partly sunny"},
                "clock": {"enabled": values["clockEnabled"], "format": values["clockFormat"],
                          "style": values["clockStyle"], "corner": values["clockCorner"],
                          "combined": values["combineWidgets"], "text": "1:20 PM"}}


class WeatherMenuTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeAPI()
        self.state = MENU["initial"]("weather-clock", self.api)

    def tap(self, *actions):
        for action in actions:
            MENU["tap"](self.state, action, self.api)

    def rows(self):
        return MENU["view"](self.state)["buttons"]

    def test_both_tabs_expose_controls_and_fit_the_frame(self):
        weather = {row[5] for row in self.rows()}
        self.assertTrue({"enabled", "hourlyForecastEnabled", "units", "corner", "showLocation", "showSource",
                         "weather-location", "weather-refresh", "weather-save", "back-settings"} <= weather)
        for tab in ("tab-weather", "tab-clock"):
            self.tap(tab)
            rows = self.rows()
            for index, (x, y, width, height, *_) in enumerate(rows):
                self.assertTrue(0 <= x < x + width <= 1280 and 250 <= y < y + height <= 745)
                for l, t, w, h, *_ in rows[:index]:
                    self.assertTrue(x + width <= l or l + w <= x or y + height <= t or t + h <= y)
        clock = {row[5] for row in self.rows()}
        self.assertTrue({"clockEnabled", "clockStyle", "clockFormat", "clockCorner", "combineWidgets",
                         "weather-save", "back-settings"} <= clock)

    def test_hourly_forecast_defaults_on_and_saves_independently(self):
        del self.api.values["hourlyForecastEnabled"]
        self.state = MENU["initial"]("weather-clock", self.api)
        self.assertTrue(self.state["draft"]["hourlyForecastEnabled"])
        self.tap("hourlyForecastEnabled", "weather-save")
        self.assertEqual(self.api.calls[-1], ("/api/weather", {"hourlyForecastEnabled": False}))
        self.state = MENU["initial"]("weather-clock", self.api)
        self.assertTrue(self.state["draft"]["enabled"])
        self.assertFalse(self.state["draft"]["hourlyForecastEnabled"])
        self.assertIn("Show hourly forecast: Off", [row[4] for row in self.rows()])
        self.tap("hourlyForecastEnabled", "weather-save")
        self.assertEqual(self.api.calls[-1], ("/api/weather", {"hourlyForecastEnabled": True}))

    def test_save_sends_only_the_user_edits_from_both_tabs(self):
        self.tap("units", "showSource", "tab-clock", "clockStyle", "clockFormat", "clockCorner", "combineWidgets")
        self.api.values["showLocation"] = False
        self.tap("weather-save")
        self.assertEqual(self.api.calls[-1], ("/api/weather", {
            "units": "celsius", "showSource": False, "clockStyle": "analog", "clockFormat": "24",
            "clockCorner": "upper-right", "combineWidgets": True,
        }))
        self.assertFalse(self.state["draft"]["showLocation"])
        self.assertEqual(self.state["draft"], self.api.values)
        self.assertEqual(self.state["message"], "Weather and clock settings saved.")

    def test_refresh_preserves_pending_changes(self):
        self.tap("units")
        self.api.temperature = 77
        self.api.values["clockEnabled"] = False
        self.tap("weather-refresh")
        self.assertEqual(self.api.calls[-1], ("/api/weather/refresh", {}))
        self.assertEqual(MENU["changes"](self.state), {"units": "celsius"})
        self.assertFalse(self.state["draft"]["clockEnabled"])
        self.assertIn("25°C", MENU["weather_line"](self.state))

    def test_failed_save_leaves_the_draft_available(self):
        self.tap("showSource")
        self.api.fail = True
        self.tap("weather-save")
        self.assertEqual(MENU["changes"](self.state), {"showSource": False})
        self.assertIn("Could not save", self.state["message"])


if __name__ == "__main__":
    unittest.main()
