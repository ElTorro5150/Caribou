import importlib.util
import json
from pathlib import Path
import struct
import unittest
import test_app as app_tests


class StartupRoutesTests(unittest.TestCase):
    setUp = app_tests.Steve5150AppTests.setUp
    tearDown = app_tests.Steve5150AppTests.tearDown
    origin_headers = app_tests.Steve5150AppTests.origin_headers
    authenticate_test_client = app_tests.Steve5150AppTests.authenticate_test_client

    def test_preferences_require_auth_and_origin(self):
        self.assertEqual(self.client.get('/api/startup-splash').status_code,401)
        self.authenticate_test_client()
        self.assertEqual(self.client.post('/api/startup-splash',json={'enabled':True},headers={'Origin':'https://evil.example'}).status_code,403)

    def test_preferences_only_allow_boolean_and_preserve_other_files(self):
        self.app.config['STARTUP_SPLASH_FILE'] = str(Path(self.tmp.name)/'startup.json')
        self.authenticate_test_client()
        for value in ({'enabled':'yes'},{'enabled':True,'command':'reboot'},[],None):
            self.assertEqual(self.client.post('/api/startup-splash',json=value,headers=self.origin_headers()).status_code,400)
        r=self.client.post('/api/startup-splash',json={'enabled':False},headers=self.origin_headers())
        self.assertEqual(r.status_code,200)
        self.assertFalse(self.client.get('/api/startup-splash').get_json()['enabled'])
        self.assertEqual(json.loads(Path(self.app.config['STARTUP_SPLASH_FILE']).read_text()),{'enabled':False})


class FramebufferGuardTests(unittest.TestCase):
    def test_supported_layout_and_refusals_without_device_writes(self):
        p=Path(__file__).resolve().parents[2]/'scripts/steve-startup-splash.py'
        spec=importlib.util.spec_from_file_location('splash_writer',p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        data=[1024,600,1024,1200,0,0,32,0,16,8,0,8,8,0,0,8,0,24,8,0]
        pack=lambda v:struct.pack('20I',*v)
        self.assertEqual(m.validate_screen(pack(data),4096,1024*600*4),2)
        for index,value in [(0,800),(3,1201),(4,1),(5,1),(6,16),(8,0),(17,0)]:
            bad=data.copy();bad[index]=value
            with self.assertRaises(ValueError):m.validate_screen(pack(bad),4096,1024*600*4)
        with self.assertRaises(ValueError):m.validate_screen(pack(data),8192,1024*600*4)
        with self.assertRaises(ValueError):m.validate_screen(pack(data),4096,20)
