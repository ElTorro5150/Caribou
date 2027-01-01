import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from steve5150.weather import parse_settings, save_settings, load_settings, api_payload

class WeatherPreferencesTests(unittest.TestCase):
    def test_random_and_units_persist_without_changing_cached_weather(self):
        settings=parse_settings({"enabled":True,"corner":"random","units":"celsius"})
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"weather.json"
            save_settings(path,settings)
            self.assertEqual(load_settings(path),settings)
        cache={"temperatureF":68}
        payload=api_payload(settings,cache)
        self.assertEqual((payload["corner"],payload["units"]),("random","celsius"))
        self.assertEqual(cache,{"temperatureF":68})
    def test_legacy_defaults_and_invalid_preferences(self):
        self.assertEqual(parse_settings({"enabled":True}).units,"fahrenheit")
        self.assertEqual(parse_settings({"clockEnabled": True}).clockStyle, "digital")
        for data in [{"units":"kelvin"},{"units":None},{"corner":"anywhere"},{"clockStyle":"invalid"},{"clockStyle":None}]:
            with self.assertRaises(ValueError):parse_settings(data)

    def test_analog_clock_persists_format_and_uses_device_local_time(self):
        settings = parse_settings({"clockEnabled": True, "clockStyle": "analog", "clockFormat": "24"})
        source = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=source) as directory:
            path = Path(directory) / "weather.json"
            save_settings(path, settings)
            loaded = load_settings(path)
        self.assertEqual(loaded, settings)
        payload = api_payload(loaded, None, now=datetime(2026, 12, 6, 12, 30, tzinfo=timezone.utc),
                              clock_timezone="Asia/Kolkata")["clock"]
        self.assertEqual((payload["style"], payload["format"], payload["text"]), ("analog", "24", "18:00"))
        self.assertEqual((payload["hour"], payload["minute"]), (18, 0))
