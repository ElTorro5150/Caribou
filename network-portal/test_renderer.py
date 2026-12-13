import unittest
from unittest.mock import Mock
from renderer import web_address,secure_settings,SETTINGS

class RendererBoundaryTests(unittest.TestCase):
    def test_standard_http_https_and_fragment(self):
        for value in ['http://login.example/','https://login.example:443/form#finish','http://10.20.30.1/','https://[2606:4700:4700::1111]/']:
            self.assertEqual(web_address(value),value)
    def test_http_opennds_navigation_allowed_but_nonstandard_tls_refused(self):
        self.assertEqual(web_address('http://10.42.0.1:2050/login'),'http://10.42.0.1:2050/login')
        with self.assertRaises(ValueError):web_address('https://10.42.0.1:2050/login')

    def test_file_external_app_data_and_credentials_refused(self):
        for value in ['file:///etc/passwd','data:text/html,test','javascript:alert(1)','mailto:owner@example.org',
              'https://user:password@login.example/','http://steve.local:5150/','http://login.example:22/',
              'http://login.example/\nother','http://login.example/a b','http://fÃ¶Ã¶.example/','http://login.example:0/']:
            with self.subTest(value=value),self.assertRaises(ValueError):web_address(value)
    def test_required_security_settings_are_read_back(self):
        settings=Mock();values={}
        settings.set_property.side_effect=lambda name,value:values.__setitem__(name,value)
        settings.get_property.side_effect=lambda name:values.get(name)
        secure_settings(settings);self.assertEqual(values,SETTINGS)
    def test_missing_or_ignored_setting_refuses_start(self):
        settings=Mock();settings.find_property.return_value=None
        with self.assertRaisesRegex(RuntimeError,'unavailable'):secure_settings(settings)
        settings=Mock();settings.get_property.return_value=True
        with self.assertRaisesRegex(RuntimeError,'not-applied'):secure_settings(settings)

if __name__=='__main__':unittest.main()
