import datetime as dt,json,tempfile,unittest
from pathlib import Path, PurePosixPath
from unittest.mock import patch
from steve5150 import weather
from steve5150.tests import test_app as app_tests
class ClockLogicTests(unittest.TestCase):
 def test_legacy_defaults_and_validation(self):
  self.assertFalse(weather.parse_settings({"enabled":True}).clockEnabled)
  for bad in ({"clockEnabled":1},{"combineWidgets":"true"},{"clockFormat":"seconds"},{"clockCorner":"center"},{"showSource":None}):
   with self.assertRaises(ValueError):weather.parse_settings(bad)
 def test_preferences_persist_with_independent_visibility(self):
  s=weather.parse_settings({"enabled":False,"clockEnabled":True,"clockFormat":"24","clockCorner":"random","combineWidgets":True})
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'settings.json';weather.save_settings(p,s);self.assertEqual(weather.load_settings(p),s)
 def test_chicago_dst_and_midnight(self):
  s=weather.WeatherSettings(clockEnabled=True)
  summer=weather.api_payload(s,None,now=dt.datetime(2026,7,1,5,0,tzinfo=dt.timezone.utc))
  self.assertEqual(summer['clock']['text'],'12:00 AM')
  winter=weather.api_payload(s,None,now=dt.datetime(2026,1,1,18,7,30,tzinfo=dt.timezone.utc))
  self.assertEqual(winter['clock']['text'],'12:07 PM');self.assertEqual(winter['clock']['nextTickSeconds'],30)
 def test_device_clock_zone_is_independent_of_weather_zone(self):
  location = {"label": "Fayetteville, Arkansas", "latitude": 36.06, "longitude": -94.16,
              "timezone": "America/Chicago"}
  settings = weather.WeatherSettings(clockEnabled=True, location=location)
  instant = dt.datetime(2026, 12, 3, 20, 8, tzinfo=dt.timezone.utc)
  central = weather.api_payload(settings, None, now=instant)
  mountain = weather.api_payload(settings, None, now=instant, clock_timezone="America/Denver")
  self.assertEqual(central["clock"]["text"], "2:08 PM")
  self.assertEqual(mountain["clock"]["text"], "1:08 PM")
  self.assertEqual(mountain["clock"]["timezone"], "America/Denver")
  self.assertEqual(mountain["timezone"], "America/Chicago")
  self.assertEqual(mountain["isDay"], central["isDay"])
 def test_24_hour_foreign_zone_and_true_source(self):
  loc={"id":2643743,"label":"London, England, United Kingdom","latitude":51.50853,"longitude":-0.12574,"timezone":"Europe/London","country":"GB"}
  s=weather.WeatherSettings(clockEnabled=True,clockFormat='24',location=loc)
  p=weather.api_payload(s,{"latitude":51.50853,"longitude":-0.12574,"source":"Open-Meteo"},now=dt.datetime(2026,7,1,12,0,tzinfo=dt.timezone.utc))
  self.assertEqual(p['clock']['text'],'13:00');self.assertEqual(p['sourceLabel'],'Open-Meteo');self.assertNotIn('Drake',p['sourceLabel'])
  p=weather.api_payload(weather.WeatherSettings(),{"station":"KFYV","stationName":"Fayetteville, Drake Field"})
  self.assertEqual(p['sourceLabel'],'Fayetteville, Drake Field \u00b7 KFYV')
class ClockApiTests(unittest.TestCase):
 setUp=app_tests.Steve5150AppTests.setUp
 tearDown=app_tests.Steve5150AppTests.tearDown
 authenticate_test_client=app_tests.Steve5150AppTests.authenticate_test_client
 origin_headers=app_tests.Steve5150AppTests.origin_headers
 def test_authenticated_origin_and_legacy_save_preserve_clock(self):
  data={"enabled":False,"clockEnabled":True,"clockStyle":"analog","clockFormat":"24","clockCorner":"random","combineWidgets":True}
  self.assertEqual(self.client.post('/api/weather',headers=self.origin_headers(),json=data).status_code,401)
  self.authenticate_test_client()
  with patch('steve5150.app.refresh_widgets_if_active') as refresh:
   r=self.client.post('/api/weather',headers={"Origin":"https://evil.example"},json=data);self.assertEqual(r.status_code,403);refresh.assert_not_called()
   r=self.client.post('/api/weather',headers=self.origin_headers(),json=data);self.assertEqual(r.status_code,200);self.assertTrue(r.get_json()['clock']['enabled']);refresh.assert_called_once()
   r=self.client.post('/api/weather',headers=self.origin_headers(),json={"enabled":True,"corner":"upper-left"});self.assertTrue(r.get_json()['clock']['enabled']);self.assertEqual(r.get_json()['clock']['format'],'24');self.assertEqual(r.get_json()['clock']['style'],'analog')
 def test_clock_internal_route_keeps_lan_boundary(self):
  r=self.client.get('/internal/weather',headers={'X-Forwarded-For':'192.168.1.1'});self.assertEqual(r.status_code,404)
 def test_clock_route_reads_updated_system_zone_each_time(self):
  self.app.config["CLOCK_LOCALTIME"] = "/etc/localtime"
  with patch("steve5150.app.Path") as path:
   path.return_value.resolve.side_effect = [
       PurePosixPath("/usr/share/zoneinfo/America/Chicago"),
       PurePosixPath("/usr/share/zoneinfo/America/Denver"),
   ]
   central = self.client.get("/internal/weather").get_json()
   mountain = self.client.get("/internal/weather").get_json()
  self.assertEqual(central["clock"]["timezone"], "America/Chicago")
  self.assertEqual(mountain["clock"]["timezone"], "America/Denver")
  self.assertEqual(mountain["timezone"], central["timezone"])

class FrameTimeZoneApiTests(unittest.TestCase):
    setUp = app_tests.Steve5150AppTests.setUp
    tearDown = app_tests.Steve5150AppTests.tearDown
    authenticate_test_client = app_tests.Steve5150AppTests.authenticate_test_client
    origin_headers = app_tests.Steve5150AppTests.origin_headers
    forecast = {"id": 2988507, "label": "Paris, France", "latitude": 48.86,
                "longitude": 2.35, "timezone": "Europe/Paris", "country": "FR"}
    forecast_reading = {"temperatureF": 54, "latitude": 48.86, "longitude": 2.35}
    schedule = {"enabled": True, "wakeTime": "06:30", "sleepTime": "21:15"}

    def save_forecast_location(self):
        response = self.client.post("/api/weather", headers=self.origin_headers(), json={
            "locationId": self.forecast["id"], "enabled": True, "clockEnabled": True,
        })
        self.assertEqual(response.status_code, 200)
        return response

    def test_native_clock_and_schedule_keep_system_zone_after_forecast_change(self):
        self.authenticate_test_client()
        self.app.config["CLOCK_LOCALTIME"] = "/etc/localtime"
        localtime = PurePosixPath("/usr/share/zoneinfo/America/Denver")
        self.schedule_file.write_text(json.dumps({**self.schedule, "timezone": "Europe/London"}), encoding="utf-8")
        with (patch.object(Path, "resolve", return_value=localtime),
              patch("steve5150.app.resolve_location", return_value=self.forecast),
              patch("steve5150.app.refresh_widgets_if_active"),
              patch("steve5150.app.refresh_weather", return_value=self.forecast_reading)):
            saved = self.save_forecast_location()
            public = self.client.get("/api/weather")
            refreshed = self.client.post("/api/weather/refresh", headers=self.origin_headers())
            slideshow = self.client.get("/internal/weather")
            slideshow_refresh = self.client.post("/internal/weather/refresh")
            schedule = self.client.get("/api/display-schedule").get_json()
            self.assertEqual(schedule, {**self.schedule, "timezone": "America/Denver"})
            upload = self.client.post("/api/display-schedule", headers=self.origin_headers(),
                                      json={**self.schedule, "timezone": "Europe/Paris"})
            self.assertEqual(upload.status_code, 200)
            self.assertEqual(upload.get_json()["timezone"], "America/Denver")
        for response in (saved, public, refreshed, slideshow, slideshow_refresh):
            self.assertEqual(response.status_code, 200)
            payload = response.get_json()
            self.assertEqual(payload["timezone"], "Europe/Paris")
            self.assertEqual(payload["clock"]["timezone"], "America/Denver")
            self.assertTrue(payload["usesSystemTimezone"])
        self.assertEqual(refreshed.get_json()["weather"]["temperatureF"], 54)

    def test_legacy_clock_and_schedule_remain_forecast_location_linked(self):
        self.authenticate_test_client()
        self.app.config["CLOCK_LOCALTIME"] = None
        self.schedule_file.write_text(json.dumps({**self.schedule, "timezone": "America/Denver"}), encoding="utf-8")
        with (patch("steve5150.app.resolve_location", return_value=self.forecast),
              patch("steve5150.app.refresh_widgets_if_active")):
            payload = self.save_forecast_location().get_json()
        self.assertEqual(payload["clock"]["timezone"], "Europe/Paris")
        self.assertNotIn("usesSystemTimezone", payload)
        self.assertEqual(self.client.get("/api/display-schedule").get_json()["timezone"], "Europe/Paris")
        update = self.client.post("/api/display-schedule", headers=self.origin_headers(), json=self.schedule)
        self.assertEqual(update.status_code, 200)
        self.assertEqual(update.get_json()["timezone"], "Europe/Paris")

    def test_unreadable_native_zone_keeps_last_saved_schedule_zone(self):
        self.authenticate_test_client()
        self.app.config["CLOCK_LOCALTIME"] = "/etc/localtime"
        self.schedule_file.write_text(json.dumps({**self.schedule, "timezone": "America/Denver"}), encoding="utf-8")
        with (patch.object(Path, "resolve", side_effect=FileNotFoundError),
              patch("steve5150.app.resolve_location", return_value=self.forecast),
              patch("steve5150.app.refresh_widgets_if_active")):
            payload = self.save_forecast_location().get_json()
        self.assertEqual(payload["clock"]["timezone"], "America/Denver")
        self.assertEqual(self.client.get("/api/display-schedule").get_json()["timezone"], "America/Denver")

class ClockFrameOSTests(unittest.TestCase):
 def test_menu_not_interrupted_and_active_photo_held(self):
  from steve5150 import frameos_control as f
  with patch.object(f,'get_frameos_status',return_value={'sceneId':f.SYSTEM_ID}),patch.object(f,'_json_request') as send:
   self.assertFalse(f.refresh_widgets_if_active('unused'));send.assert_not_called()
  with patch.object(f,'get_frameos_status',return_value={'sceneId':f.SLIDESHOW_ID}),patch.object(f,'_access_key',return_value='fixture-key'),patch.object(f,'_json_request') as send:
   self.assertTrue(f.refresh_widgets_if_active('unused'));self.assertEqual(send.call_args.kwargs['payload']['state'],{'navCommand':'hold'})

class DaylightTests(unittest.TestCase):
    def test_location_day_night_and_polar_seasons(self):
        from steve5150.weather import is_daylight
        import datetime as dt
        utc=dt.timezone.utc
        self.assertFalse(is_daylight(36.0,-94.0,dt.datetime(2026,10,11,1,0,tzinfo=utc)))
        self.assertTrue(is_daylight(36.0,-94.0,dt.datetime(2026,10,10,18,0,tzinfo=utc)))
        self.assertTrue(is_daylight(80,0,dt.datetime(2026,6,21,0,0,tzinfo=utc)))
        self.assertFalse(is_daylight(80,0,dt.datetime(2026,12,21,12,0,tzinfo=utc)))

class ClockDateTests(unittest.TestCase):
    def test_date_uses_location_at_midnight(self):
        p=weather.api_payload(weather.WeatherSettings(),None,now=dt.datetime(2026,10,11,1,17,tzinfo=dt.timezone.utc))
        self.assertEqual(p['clock']['date'],'Saturday October 10, 2026')
        p=weather.api_payload(weather.WeatherSettings(),None,now=dt.datetime(2026,10,11,6,1,tzinfo=dt.timezone.utc))
        self.assertEqual(p['clock']['date'],'Sunday October 11, 2026')
