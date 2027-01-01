import datetime as dt,json,tempfile,unittest
from pathlib import Path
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
 def test_24_hour_foreign_zone_and_true_source(self):
  loc={"id":2643743,"label":"London, England, United Kingdom","latitude":51.50853,"longitude":-0.12574,"timezone":"Europe/London","country":"GB"}
  s=weather.WeatherSettings(clockEnabled=True,clockFormat='24',location=loc)
  p=weather.api_payload(s,{"latitude":51.50853,"longitude":-0.12574,"source":"Open-Meteo"},now=dt.datetime(2026,7,1,12,0,tzinfo=dt.timezone.utc))
  self.assertEqual(p['clock']['text'],'13:00');self.assertEqual(p['sourceLabel'],'Open-Meteo');self.assertNotIn('O Hare',p['sourceLabel'])
  p=weather.api_payload(weather.WeatherSettings(),{"station":"KORD","stationName":"Chicago, O Hare"})
  self.assertEqual(p['sourceLabel'],'Chicago, O Hare \u00b7 KORD')
class ClockApiTests(unittest.TestCase):
 setUp=app_tests.Steve5150AppTests.setUp
 tearDown=app_tests.Steve5150AppTests.tearDown
 authenticate_test_client=app_tests.Steve5150AppTests.authenticate_test_client
 origin_headers=app_tests.Steve5150AppTests.origin_headers
 def test_authenticated_origin_and_legacy_save_preserve_clock(self):
  data={"enabled":False,"clockEnabled":True,"clockFormat":"24","clockCorner":"random","combineWidgets":True}
  self.assertEqual(self.client.post('/api/weather',headers=self.origin_headers(),json=data).status_code,401)
  self.authenticate_test_client()
  with patch('steve5150.app.refresh_widgets_if_active') as refresh:
   r=self.client.post('/api/weather',headers={"Origin":"https://evil.example"},json=data);self.assertEqual(r.status_code,403);refresh.assert_not_called()
   r=self.client.post('/api/weather',headers=self.origin_headers(),json=data);self.assertEqual(r.status_code,200);self.assertTrue(r.get_json()['clock']['enabled']);refresh.assert_called_once()
   r=self.client.post('/api/weather',headers=self.origin_headers(),json={"enabled":True,"corner":"upper-left"});self.assertTrue(r.get_json()['clock']['enabled']);self.assertEqual(r.get_json()['clock']['format'],'24')
 def test_clock_internal_route_keeps_lan_boundary(self):
  r=self.client.get('/internal/weather',headers={'X-Forwarded-For':'192.168.1.1'});self.assertEqual(r.status_code,404)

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
