import copy
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
import test_app as app_tests
from steve5150 import support_control


class BrokerGuardTests(unittest.TestCase):
    def setUp(self):
        p=Path(__file__).resolve().parents[2]/'scripts/steve-remote-support-broker.py'
        s=importlib.util.spec_from_file_location('support_broker',p)
        self.broker=importlib.util.module_from_spec(s);s.loader.exec_module(self.broker)
        self.origin='https://frame.example.ts.net'
        self.serve={'TCP':{'443':{'HTTPS':True}},'Web':{'frame.example.ts.net:443':{'Handlers':{'/':{'Proxy':'http://127.0.0.1:5152'}}}}}

    def test_only_fixed_confirmed_pause_resume_commands(self):
        self.assertEqual(self.broker.action_command({'action':'resume','confirmation':'Resume'}),
                         ['/usr/bin/tailscale','set','--ssh=true','--shields-up=false'])
        for bad in ({'action':'resume','confirmation':'Pause'},{'action':'resume; reboot','confirmation':'Resume'},
                    {'action':'resume','confirmation':'Resume','port':8787},[],{'action':['resume'],'confirmation':'Resume'}):
            with self.assertRaises(ValueError):self.broker.action_command(bad)

    def test_resume_requires_exact_https_backend_without_funnel(self):
        self.broker.validate_serve(self.serve,self.origin)
        cases=[]
        v=copy.deepcopy(self.serve);v['AllowFunnel']={'frame.example.ts.net:443':True};cases.append(v)
        v=copy.deepcopy(self.serve);v['TCP']['8787']={'TCPForward':'127.0.0.1:8787'};cases.append(v)
        v=copy.deepcopy(self.serve);v['Web']['frame.example.ts.net:443']['Handlers']['/']['Proxy']='http://0.0.0.0:5151';cases.append(v)
        v=copy.deepcopy(self.serve);v['Web']['frame.example.ts.net:443']['Handlers']['/private']={'Path':'/private'};cases.append(v)
        for bad in cases:
            with self.assertRaises(ValueError):self.broker.validate_serve(bad,self.origin)

    def test_failed_resume_gate_does_not_run_state_change(self):
        with patch.object(self.broker,'readiness',side_effect=ValueError('not_ready')),patch.object(self.broker,'execute') as execute:
            with self.assertRaises(ValueError):self.broker.handle({'action':'resume','confirmation':'Resume'})
        execute.assert_not_called()

    def test_pause_does_not_require_readiness(self):
        with patch.object(self.broker,'readiness',side_effect=ValueError('not_ready')),patch.object(self.broker,'execute') as execute:
            result=self.broker.handle({'action':'pause','confirmation':'Pause'})
        self.assertTrue(result['ok'])
        execute.assert_called_once_with(['/usr/bin/tailscale','set','--shields-up=true','--ssh=false'])


class SupportControlRoutesTests(unittest.TestCase):
    setUp=app_tests.Steve5150AppTests.setUp
    tearDown=app_tests.Steve5150AppTests.tearDown
    origin_headers=app_tests.Steve5150AppTests.origin_headers
    authenticate_test_client=app_tests.Steve5150AppTests.authenticate_test_client

    def test_control_requires_session_origin_and_typed_confirmation(self):
        payload={'action':'resume','confirmation':'Resume'}
        self.assertEqual(self.client.post('/api/support/action',json=payload,headers=self.origin_headers()).status_code,401)
        self.authenticate_test_client()
        self.assertEqual(self.client.post('/api/support/action',json=payload,headers={'Origin':'https://evil.example'}).status_code,403)
        with patch.object(support_control,'request_action') as request:
            self.assertEqual(self.client.post('/api/support/action',json={'action':'resume','confirmation':'yes'},headers=self.origin_headers()).status_code,400)
        request.assert_not_called()

    def test_confirmed_action_only_passes_fixed_action(self):
        self.authenticate_test_client()
        with patch.object(support_control,'request_action',return_value={'ok':True}) as request:
            response=self.client.post('/api/support/action',json={'action':'pause','confirmation':'Pause'},headers=self.origin_headers())
        self.assertEqual(response.status_code,200);request.assert_called_once_with('pause')
