import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo
from steve5150 import weather, display_control
from steve5150.tests import test_app as app_tests

LONDON={"id":2643743,"label":"London, England, United Kingdom","latitude":51.50853,"longitude":-0.12574,"timezone":"Europe/London","country":"GB"}

class LocationApiTests(unittest.TestCase):
    setUp = app_tests.Steve5150AppTests.setUp
    tearDown = app_tests.Steve5150AppTests.tearDown
    authenticate_test_client = app_tests.Steve5150AppTests.authenticate_test_client
    origin_headers = app_tests.Steve5150AppTests.origin_headers
    def test_selected_postal_search_text_persists_with_preferences(self):
        self.authenticate_test_client()
        for query in ('90210','72701','London'):
            with self.subTest(query=query),patch('steve5150.app.resolve_location',return_value=LONDON):
                response=self.client.post('/api/weather',headers=self.origin_headers(),json={'locationId':2643743,'locationQuery':query,'enabled':True})
                self.assertEqual(response.status_code,200)
                self.assertEqual(self.client.get('/api/weather').get_json()['locationQuery'],query)
                self.assertEqual(weather.load_settings(self.weather_settings_file).locationQuery,query)
                self.client.post('/api/weather',headers=self.origin_headers(),json={'clockEnabled':True})
                self.assertEqual(self.client.get('/api/weather').get_json()['locationQuery'],query)

    def test_invalid_postal_search_text_never_changes_settings(self):
        self.authenticate_test_client()
        for value in (123,None,'x'*101,'90210\n'):
            with self.subTest(value=value):
                self.assertEqual(self.client.post('/api/weather',headers=self.origin_headers(),json={'locationQuery':value}).status_code,400)

    def test_default_weather_links_zone_without_enabling_schedule_or_changing_times(self):
        self.authenticate_test_client()
        original={"enabled":False,"wakeTime":"05:30","sleepTime":"19:30","timezone":"UTC"}
        self.schedule_file.write_text(json.dumps(original))
        response=self.client.post("/api/weather",headers=self.origin_headers(),json={"enabled":True})
        self.assertEqual(response.status_code,200)
        self.assertEqual(json.loads(self.schedule_file.read_text()),{**original,"timezone":"America/Chicago"})

    def test_default_clock_alone_links_zone(self):
        self.authenticate_test_client()
        self.schedule_file.write_text(json.dumps({"enabled":False,"wakeTime":"07:30","sleepTime":"19:30","timezone":"UTC"}))
        response=self.client.post("/api/weather",headers=self.origin_headers(),json={"enabled":False,"clockEnabled":True})
        self.assertEqual(response.status_code,200)
        self.assertEqual(json.loads(self.schedule_file.read_text())["timezone"],"America/Chicago")

    def test_schedule_save_repairs_legacy_zone_from_configured_weather(self):
        self.authenticate_test_client()
        weather.save_settings(self.app.config["WEATHER_SETTINGS_FILE"],weather.WeatherSettings(enabled=True))
        self.schedule_file.write_text(json.dumps({"enabled":False,"wakeTime":"07:30","sleepTime":"19:30","timezone":"UTC"}))
        response=self.client.post("/api/display-schedule",headers=self.origin_headers(),json={"enabled":True,"wakeTime":"05:30","sleepTime":"19:30","timezone":"Asia/Tokyo"})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.get_json()["timezone"],"America/Chicago")

    def test_unconfigured_weather_does_not_guess_schedule_zone(self):
        self.authenticate_test_client()
        self.schedule_file.write_text(json.dumps({"enabled":False,"wakeTime":"07:30","sleepTime":"19:30","timezone":"UTC"}))
        response=self.client.post("/api/display-schedule",headers=self.origin_headers(),json={"enabled":False,"wakeTime":"05:30","sleepTime":"19:30"})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.get_json()["timezone"],"UTC")

    def test_disabling_default_widgets_does_not_reset_existing_zone(self):
        self.authenticate_test_client()
        original={"enabled":False,"wakeTime":"07:30","sleepTime":"19:30","timezone":"Europe/London"}
        self.schedule_file.write_text(json.dumps(original))
        response=self.client.post("/api/weather",headers=self.origin_headers(),json={"enabled":False,"clockEnabled":False})
        self.assertEqual(response.status_code,200)
        self.assertEqual(json.loads(self.schedule_file.read_text()),original)

    def test_location_search_requires_auth_and_country_validation(self):
        with patch("steve5150.app.search_locations",return_value=[LONDON]) as lookup:
            self.assertEqual(self.client.get("/api/weather/locations?query=London&country=GB").status_code,401)
            lookup.assert_not_called()
            self.authenticate_test_client()
            response=self.client.get("/api/weather/locations?query=London&country=GB")
            self.assertEqual(response.get_json()["locations"],[LONDON])
            lookup.assert_called_once_with("London","GB")

    def test_location_save_preserves_clock_times_and_links_zone(self):
        self.authenticate_test_client()
        self.schedule_file.write_text(json.dumps({"enabled":True,"wakeTime":"05:00","sleepTime":"19:30"}))
        with patch("steve5150.app.resolve_location",return_value=LONDON):
            response=self.client.post("/api/weather",headers=self.origin_headers(),json={"enabled":True,"corner":"upper-right","locationId":2643743})
        self.assertEqual(response.status_code,200,response.get_data(as_text=True))
        schedule=json.loads(self.schedule_file.read_text())
        self.assertEqual((schedule["wakeTime"],schedule["sleepTime"],schedule["timezone"]),("05:00","19:30","Europe/London"))
        response=self.client.post("/api/display-schedule",headers=self.origin_headers(),json={"enabled":True,"wakeTime":"06:00","sleepTime":"20:00"})
        self.assertEqual(response.get_json()["timezone"],"Europe/London")
        with patch("steve5150.app.resolve_location") as lookup:
            self.client.post("/api/weather",headers=self.origin_headers(),json={"enabled":False,"corner":"lower-left"})
            lookup.assert_not_called()
        self.assertEqual(self.client.get("/api/weather").get_json()["timezone"],"Europe/London")

    def test_failed_or_forged_location_never_changes_existing_settings(self):
        self.authenticate_test_client()
        original={"enabled":True,"wakeTime":"05:00","sleepTime":"19:30"}
        self.schedule_file.write_text(json.dumps(original))
        for payload in [{"enabled":True,"locationId":True},{"enabled":True,"locationId":"2643743"},{"enabled":True,"location":LONDON}]:
            self.assertEqual(self.client.post("/api/weather",headers=self.origin_headers(),json=payload).status_code,400)
        with patch("steve5150.app.resolve_location",side_effect=OSError("network")):
            self.assertGreaterEqual(self.client.post("/api/weather",headers=self.origin_headers(),json={"enabled":True,"locationId":2643743}).status_code,500)
        self.assertFalse(Path(self.app.config["WEATHER_SETTINGS_FILE"]).exists())
        self.assertEqual(json.loads(self.schedule_file.read_text()),original)

    def test_wrong_origin_prevents_lookup(self):
        self.authenticate_test_client()
        with patch("steve5150.app.resolve_location") as lookup:
            self.assertEqual(self.client.post("/api/weather",headers={"Origin":"https://evil.example"},json={"enabled":True,"locationId":2643743}).status_code,403)
            lookup.assert_not_called()

    def test_foreign_manual_control_requires_updated_root_scheduler(self):
        self.authenticate_test_client()
        self.schedule_file.write_text(json.dumps({"enabled":True,"wakeTime":"05:00","sleepTime":"19:30","timezone":"Europe/London"}))
        with patch("steve5150.display_control.status_payload",return_value={"ready":True,"timezoneSupported":False}):
            response=self.client.post("/api/display-control",headers=self.origin_headers(),json={"mode":"awake"})
        self.assertEqual(response.status_code,503)
        self.assertFalse(Path(self.app.config["DISPLAY_CONTROL_FILE"]).exists())

    def test_storage_failure_restores_previous_schedule_and_location(self):
        self.authenticate_test_client()
        original={"enabled":True,"wakeTime":"05:00","sleepTime":"19:30"}
        self.schedule_file.write_text(json.dumps(original))
        with patch("steve5150.app.resolve_location",return_value=LONDON), patch("steve5150.app.save_weather_settings",side_effect=OSError("disk")):
            response=self.client.post("/api/weather",headers=self.origin_headers(),json={"enabled":True,"locationId":2643743})
        self.assertEqual(response.status_code,500)
        self.assertEqual(json.loads(self.schedule_file.read_text()),original)
        self.assertFalse(Path(self.app.config["WEATHER_SETTINGS_FILE"]).exists())

    def test_stale_cache_does_not_show_old_location(self):
        self.authenticate_test_client()
        weather.save_settings(self.app.config["WEATHER_SETTINGS_FILE"],weather.WeatherSettings(location=LONDON))
        Path(self.app.config["WEATHER_CACHE_FILE"]).write_text(json.dumps({"latitude":36.0626,"longitude":-94.1574,"temperatureF":70}))
        self.assertIsNone(self.client.get("/api/weather").get_json()["weather"])

class LocationLogicTests(unittest.TestCase):
    def test_fixed_lookup_urls_validate_country_and_query(self):
        for q,c in [("x","US"),("London","../"),(42,"US")]:
            with self.assertRaises(ValueError):weather.search_locations(q,c)
        with patch("steve5150.weather._request_json",return_value={"results":[]}) as get:
            self.assertEqual(weather.search_locations("10001","US"),[])
            self.assertIn("countryCode=US",get.call_args[0][0])
        with self.assertRaises(ValueError):weather._request_json("http://127.0.0.1/secret")

    def test_bad_coordinates_timezone_and_identifier_rejected(self):
        for update in [{"latitude":float("nan")},{"longitude":181},{"timezone":"../etc/passwd"},{"timezone":"Invalid/Zone"},{"id":True}]:
            with self.assertRaises(ValueError):weather.validated_location({**LONDON,**update})

    def test_global_weather_preserves_units_and_coordinate_identity(self):
        with tempfile.TemporaryDirectory() as td, patch("steve5150.weather._request_json",return_value={"current":{"temperature_2m":59.2,"weather_code":61,"time":1700000000}}):
            result=weather.refresh_global_weather(Path(td)/"weather.json",LONDON)
            self.assertEqual((result["temperatureF"],result["condition"],result["timezone"]),(59,"rain","Europe/London"))
            self.assertEqual(result["latitude"],LONDON["latitude"])

    def test_london_and_sydney_boundaries_use_local_clock(self):
        for zone in ("Europe/London","Australia/Sydney"):
            issued=int(dt.datetime(2026,10,9,4,59,tzinfo=ZoneInfo(zone)).timestamp())
            schedule={"enabled":True,"wakeTime":"05:00","sleepTime":"19:30","timezone":zone}
            self.assertEqual(display_control.next_boundary(schedule,issued)-issued,60)

    def test_london_spring_gap_skips_nonexistent_boundary(self):
        zone=ZoneInfo("Europe/London")
        issued=int(dt.datetime(2026,3,29,0,45,tzinfo=zone).timestamp())
        boundary=display_control.next_boundary({"enabled":True,"wakeTime":"01:30","sleepTime":"19:30","timezone":"Europe/London"},issued)
        self.assertEqual(dt.datetime.fromtimestamp(boundary,zone).hour,19)
