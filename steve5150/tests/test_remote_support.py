from urllib.parse import urlunsplit
import unittest
from unittest.mock import patch
import test_app as app_tests
from steve5150.remote_support import parse_configuration


class RemoteConfigurationTests(unittest.TestCase):
    def test_exact_https_origin_and_rp_id(self):
        self.assertEqual(parse_configuration({'version':1,'origin':'https://frame.example.ts.net'}),
                         {'ORIGIN':'https://frame.example.ts.net','RP_ID':'frame.example.ts.net'})

    def test_refuse_unexpected_or_ambiguous_origins(self):
        for origin in ['http://frame.example.ts.net','https://frame.example.ts.net/','https://frame.example.ts.net:443',
                       'https://frame.example.ts.net.evil.com',urlunsplit(('https', 'invalid:invalid@frame.example.ts.net', '', '', '')),
                       'https://frame.example.ts.net?q=x','https://frame.example.ts.net#x','https://frame..example.ts.net']:
            with self.assertRaises(ValueError):parse_configuration({'version':1,'origin':origin})
        with self.assertRaises(ValueError):parse_configuration({'version':True,'origin':'https://frame.example.ts.net'})


class RemoteAuthenticationBoundaryTests(unittest.TestCase):
    setUp=app_tests.Steve5150AppTests.setUp
    tearDown=app_tests.Steve5150AppTests.tearDown

    def test_tailscale_headers_do_not_bypass_local_authentication(self):
        response=self.client.get('/api/status',headers={'Tailscale-User-Login':'owner@example.com','X-Forwarded-For':'100.64.0.1'})
        self.assertEqual(response.status_code,401)

    def test_remote_instance_uses_separate_origin_and_rp_without_header_trust(self):
        config=parse_configuration({'version':1,'origin':'https://frame.example.ts.net'})
        self.app.config.update(config)
        response=self.client.get('/api/status',headers={'Tailscale-User-Login':'owner@example.com'})
        self.assertEqual(response.status_code,401)
        # A state-changing request from the LAN site's origin remains rejected.
        response=self.client.post('/api/startup-splash',json={'enabled':True},headers={'Origin':'https://steve.local:5150'})
        self.assertEqual(response.status_code,403)

    def test_remote_passkey_options_use_remote_rp(self):
        self.app.config.update(parse_configuration({'version':1,'origin':'https://frame.example.ts.net'}))
        with patch('steve5150.app.state.active_credentials',return_value=[{'credential_id':'test'}]):
            response=self.client.post('/api/auth/options',json={},headers={'Origin':'https://frame.example.ts.net'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.get_json()['rpId'],'frame.example.ts.net')
