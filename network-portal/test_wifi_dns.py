import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from wifi_dns import SelectedWifiResolver

class WifiDnsTests(unittest.TestCase):
    def setUp(self):
        self.now=100;self.selected=Mock(return_value=True);self.factory=Mock(side_effect=lambda name,kind:Mock(kind=kind,is_response=Mock(return_value=True)))
        self.resolver=SelectedWifiResolver(servers=['10.20.30.1'],local_addresses=['10.20.30.5'],deadline=200,clock=lambda:self.now,selected=self.selected,query_factory=self.factory)
    def response(self,*addresses):
        return Mock(rcode=Mock(return_value=0),resolve_chaining=Mock(return_value=SimpleNamespace(answer=[SimpleNamespace(address=a) for a in addresses])))
    def test_both_families_from_selected_dns(self):
        with patch.object(self.resolver,'_exchange',side_effect=[self.response('1.1.1.1'),self.response('2606:4700:4700::1111')]) as exchange:
            self.assertEqual(self.resolver('login.example'),['1.1.1.1','2606:4700:4700::1111'])
            self.assertTrue(all(call.args[1]=='10.20.30.1' for call in exchange.call_args_list))
    def test_each_call_is_fresh_and_keeps_private_answer_for_gate_to_reject(self):
        empty=self.response();private=self.response('127.0.0.1')
        with patch.object(self.resolver,'_exchange',side_effect=[self.response('1.1.1.1'),empty,private,empty]):
            self.assertEqual(self.resolver('login.example'),['1.1.1.1']);self.assertEqual(self.resolver('login.example'),['127.0.0.1'])
    def test_host_stub_and_appliance_resolvers_refused(self):
        for server in ['127.0.0.53','::1','10.20.30.5','0.0.0.0','224.0.0.1']:
            with self.assertRaises(ValueError):SelectedWifiResolver(servers=[server],local_addresses=['10.20.30.5'],deadline=200,clock=lambda:100,selected=lambda:True)
    def test_no_system_resolver_fallback_on_failure(self):
        with patch.object(self.resolver,'_exchange',side_effect=TimeoutError),patch('socket.getaddrinfo') as system:
            with self.assertRaisesRegex(ValueError,'unavailable'):self.resolver('login.example')
            system.assert_not_called()
    def test_wrong_response_and_wrong_family_refused(self):
        with patch.object(self.resolver,'_exchange',return_value=self.response('::1')):
            with self.assertRaisesRegex(ValueError,'family-mismatch'):self.resolver('login.example')
        self.factory.side_effect=lambda *_:Mock(is_response=Mock(return_value=False))
        with patch.object(self.resolver,'_exchange',return_value=self.response('1.1.1.1')):
            with self.assertRaisesRegex(ValueError,'does-not-match'):self.resolver('login.example')
    def test_expired_or_changed_attempt_stops_dns(self):
        self.now=200
        with self.assertRaisesRegex(ValueError,'session-ended'):self.resolver('login.example')
        self.now=100;self.selected.return_value=False
        with self.assertRaisesRegex(ValueError,'session-ended'):self.resolver('login.example')
    def test_answer_bound(self):
        with patch.object(self.resolver,'_exchange',return_value=self.response(*(['1.1.1.1']*17))):
            with self.assertRaisesRegex(ValueError,'bounded-dns-answer'):self.resolver('login.example')

if __name__=='__main__':unittest.main()
