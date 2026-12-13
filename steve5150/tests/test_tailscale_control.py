import unittest
from unittest.mock import patch
from steve5150 import tailscale_control as client


def sample():
    return {'ok':True,'installed':True,'state':'confirm-account','connected':True,
            'approved':False,'webEnabled':False,'url':None,'addresses':['100.80.1.2'],
            'canConfirm':True,'canEnable':False,'loginUrl':'https://login.tailscale.com/a/synthetic123',
            'nodeId':'synthetic-node','accountLabel':'owner@example.invalid'}


class ClientTests(unittest.TestCase):
    def test_public_status_filters_private_owner_fields(self):
        value=client.clean_status(sample());self.assertIsNone(value['loginUrl'])
        for name in ('nodeId','accountLabel'):self.assertNotIn(name,value)
    def test_owner_scope_retains_only_official_signin_address(self):
        for url in ('http://login.tailscale.com/a/synthetic123','https://evil.invalid/a/synthetic123','https://login.tailscale.com/a/synthetic123?token=hidden'):
            value=sample();value['loginUrl']=url;self.assertIsNone(client.clean_status(value,True)['loginUrl'])
        self.assertEqual(client.clean_status(sample(),True)['nodeId'],'synthetic-node')
    def test_status_failure_returns_no_login_or_account(self):
        with patch.object(client,'exchange',side_effect=OSError('private provider response')):
            value=client.status(True);self.assertEqual(value['state'],'unavailable');self.assertIsNone(value['loginUrl']);self.assertNotIn('accountLabel',value)
    def test_nonobject_action_response_is_safe_failure(self):
        for response in (None,[],True,'private provider message'):
            with patch.object(client,'exchange',return_value=response):
                self.assertEqual(client.request_action({'action':'begin-login','confirmation':'Sign in'}),{'ok':False,'error':'remote_action_unavailable'})
    def test_confirmation_and_no_arbitrary_arguments(self):
        with patch.object(client,'exchange') as exchange:
            for payload in ({'action':'begin-login','confirmation':'Sign in','authKey':'forbidden'},
                            {'action':'enable-web','confirmation':'wrong'},
                            {'action':'shell','confirmation':'shell'}):
                with self.assertRaises(ValueError):client.request_action(payload)
            exchange.assert_not_called()


if __name__=='__main__':unittest.main()
