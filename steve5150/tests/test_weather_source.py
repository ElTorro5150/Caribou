"""Selecting a US city retains real station data without mislabeling fallback."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from steve5150 import weather


US = {"id": 1, "label": "Selected US city", "latitude": 36.06258,
      "longitude": -94.15743, "timezone": "America/Chicago", "country": "US"}
FOREIGN = {"id": 2, "label": "London", "latitude": 51.5,
           "longitude": -0.12, "timezone": "Europe/London", "country": "GB"}


class WeatherSource(unittest.TestCase):
    def test_selected_us_city_uses_its_coordinates_and_real_station(self):
        responses = [
            {"properties": {"observationStations": "https://api.weather.gov/gridpoints/TSA/1,1/stations"}},
            {"features": [{"properties": {"stationIdentifier": "KFYV", "name": "Drake Field"}}]},
            {"properties": {"temperature": {"value": 20}, "textDescription": "Clear",
                            "timestamp": "2026-10-24T15:00:00Z"}},
        ]
        with tempfile.TemporaryDirectory() as temp, patch.object(weather, '_request_json', side_effect=responses) as request:
            path = Path(temp)/'weather.json'
            result = weather.refresh_weather(path, weather.WeatherSettings(location=US))
            self.assertEqual(request.call_args_list[0].args[0],
                             'https://api.weather.gov/points/36.0626,-94.1574')
            self.assertEqual(result['temperatureF'], 68)
            self.assertEqual(result['station'], 'KFYV')
            self.assertEqual((result['latitude'], result['longitude']),
                             (US['latitude'], US['longitude']))
            self.assertEqual(result['location'], US['label'])
            self.assertEqual(json.loads(path.read_text())['source'], 'National Weather Service')
            self.assertEqual(weather.api_payload(weather.WeatherSettings(location=US), result)['sourceLabel'],
                             'Drake Field · KFYV')

    def test_unavailable_us_observations_use_honestly_labeled_fallback(self):
        fallback = {'source': 'Open-Meteo', 'latitude': US['latitude'],
                    'longitude': US['longitude'], 'temperatureF': 68}
        with patch.object(weather, '_nws_weather', side_effect=OSError('unavailable')), \
             patch.object(weather, 'refresh_global_weather', return_value=fallback) as global_weather:
            result = weather.refresh_weather('unused', weather.WeatherSettings(location=US))
            global_weather.assert_called_once_with('unused', US)
            self.assertNotIn('station', result)
            self.assertEqual(weather.api_payload(weather.WeatherSettings(location=US), result)['sourceLabel'],
                             'Open-Meteo')

    def test_foreign_city_uses_global_provider_without_nws_request(self):
        with patch.object(weather, '_nws_weather') as nws, \
             patch.object(weather, 'refresh_global_weather', return_value={'source': 'Open-Meteo'}) as global_weather:
            weather.refresh_weather('unused', weather.WeatherSettings(location=FOREIGN))
            nws.assert_not_called()
            global_weather.assert_called_once_with('unused', FOREIGN)

    def test_cache_permission_error_does_not_trigger_provider_fallback(self):
        with patch.object(weather, '_nws_weather', return_value={'source': 'National Weather Service'}), \
             patch.object(weather, '_atomic_json', side_effect=PermissionError), \
             patch.object(weather, 'refresh_global_weather') as global_weather:
            with self.assertRaises(PermissionError):
                weather.refresh_weather('unused', weather.WeatherSettings(location=US))
            global_weather.assert_not_called()
