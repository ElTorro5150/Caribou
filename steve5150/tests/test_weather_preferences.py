import tempfile
import unittest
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
        for data in [{"units":"kelvin"},{"units":None},{"corner":"anywhere"}]:
            with self.assertRaises(ValueError):parse_settings(data)
