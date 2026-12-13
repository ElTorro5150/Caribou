import unittest
from unittest.mock import Mock,patch
import browser_policy as policy

class RequestTests(unittest.TestCase):
    def parse(self,target='http://login.example/form',host='login.example',method='GET',headers=''):
        return policy.parse_request(f'{method} {target} HTTP/1.1\r\nHost: {host}\r\n{headers}\r\n'.encode())
    def test_http_origin_form_and_no_proxy_connection_header(self):
        result=self.parse(target='http://login.example/form?a=1',headers='Proxy-Connection: keep-alive\r\n')
        self.assertTrue(result.forward.startswith(b'GET /form?a=1 HTTP/1.1\r\n'))
        self.assertIn(b'Connection: close',result.forward);self.assertNotIn(b'proxy-connection',result.forward)
    def test_opennds_http_port_is_parsed_without_loosening_tls_tunnels(self):
        r=self.parse('http://10.42.0.1:2050/login','10.42.0.1:2050')
        self.assertEqual((r.host,r.port),('10.42.0.1',2050))
        with self.assertRaises(ValueError):self.parse('10.42.0.1:2050','10.42.0.1:2050','CONNECT')
    def test_opennds_case_sensitive_callbacks_receive_conventional_headers(self):
        r=self.parse('http://10.42.0.1:2050/login','10.42.0.1:2050',headers='user-agent: Public synthetic browser\r\naccept: text/html\r\n')
        self.assertIn(b'Host: 10.42.0.1:2050\r\n',r.forward)
        self.assertIn(b'User-Agent: Public synthetic browser\r\n',r.forward)
        self.assertIn(b'Accept: text/html\r\n',r.forward)
        # Mirrors the pinned upstream callback's literal strcmp, without
        # weakening HTTP parsing or the separate selected-gateway gate.
        headers=dict(line.split(b': ',1) for line in r.forward.split(b'\r\n')[1:] if b': ' in line)
        self.assertEqual(headers[b'User-Agent'],b'Public synthetic browser')
        with self.assertRaises(ValueError):self.parse(headers='USER-AGENT: one\r\nuser-agent: two\r\n')
    def test_https_tunnel_keeps_tls_opaque(self):
        result=self.parse('login.example:443','login.example:443','CONNECT')
        self.assertEqual((result.host,result.port,result.forward),('login.example',443,b''))
    def test_ipv6_authority(self):
        result=self.parse('[2606:4700:4700::1111]:443','[2606:4700:4700::1111]:443','CONNECT')
        self.assertEqual(result.host,'2606:4700:4700::1111')
    def test_host_mismatch_refused(self):
        with self.assertRaisesRegex(ValueError,'host-disagrees'):self.parse(host='other.example')
    def test_credentials_fragments_nonweb_and_management_ports_refused(self):
        for target,host,method in [('http://user:pass@login.example/','login.example','GET'),
             ('http://login.example/#fragment','login.example','GET'),
             ('file:///etc/passwd','login.example','GET'),('http://login.example:5150/','login.example:5150','GET'),
             ('login.example:22','login.example:22','CONNECT'),('http://login.example:0/','login.example:0','GET')]:
            with self.subTest(target=target),self.assertRaises(ValueError):self.parse(target,host,method)
    def test_smuggling_duplicates_and_credentials_refused(self):
        for headers in ['Host: other.example\r\n','Content-Length: 1\r\nContent-Length: 2\r\n',
             'Transfer-Encoding: chunked\r\n','Proxy-Authorization: Basic private\r\n',
             'Upgrade: websocket\r\n','Folded: one\r\n continuation\r\n']:
            with self.subTest(headers=headers),self.assertRaises(ValueError):self.parse(headers=headers)
    def test_form_body_bound(self):
        self.assertEqual(self.parse(method='POST',headers='Content-Length: 42\r\n').body_bytes,42)
        for length in ('-1','100000000','1048577','1 2'):
            with self.assertRaises(ValueError):self.parse(headers='Content-Length: '+length+'\r\n')
    def test_tunnel_body_refused(self):
        with self.assertRaises(ValueError):self.parse('login.example:443','login.example:443','CONNECT','Content-Length: 2\r\n')
    def test_header_length_bound_and_control_characters(self):
        for head in [b'GET',b'x'*(policy.MAX_HEADER+1)+b'\r\n\r\n',b'GET http://login.example/ HTTP/1.1\r\nHost: login.example\nInjected: value\r\n\r\n']:
            with self.assertRaises(ValueError):policy.parse_request(head)
    def test_local_names_and_encoding_bypasses_refused(self):
        for value in ['steve','steve.local','localhost.','child.localhost','router.home.arpa','a%2elocal','127.0.0.1%00','foo@bar','foo\\bar','fÃƒÂ¶ÃƒÂ¶.example']:
            with self.subTest(value=value),self.assertRaises(ValueError):policy.host_name(value)

class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.now=100
        self.policy=policy.AddressPolicy(interface='wlan0',gateways=['10.20.30.1','fd12::1'],
            local_addresses=['192.168.123.71','10.20.30.5','2001:4860::1234'],deadline=200,clock=lambda:self.now)
    def test_opennds_port_only_at_selected_gateway(self):
        self.assertEqual(self.policy.check('10.20.30.1',2050),'10.20.30.1')
        self.assertEqual(self.policy.check('fd12::1',2050),'fd12::1')
        for address in ('1.1.1.1','10.20.30.2','192.168.123.71','127.0.0.1','::ffff:10.20.30.1'):
            with self.subTest(address=address),self.assertRaises(ValueError):self.policy.check(address,2050)
    def test_global_v4_and_v6_permitted(self):
        for value in ['1.1.1.1','2606:4700:4700::1111']:self.assertEqual(self.policy.check(value,443),value)
    def test_only_selected_private_gateways_permitted(self):
        for value in ['10.20.30.1','fd12::1']:self.assertEqual(self.policy.check(value,80),value)
        for value in ['10.20.30.2','fd12::2','192.168.1.1','100.64.0.1']:
            with self.assertRaises(ValueError):self.policy.check(value,80)
    def test_all_appliance_interface_addresses_denied(self):
        for value in ['192.168.123.71','10.20.30.5','2001:4860::1234']:
            with self.assertRaisesRegex(ValueError,'appliance'):self.policy.check(value,80)
    def test_loopback_linklocal_multicast_and_unspecified_denied(self):
        for value in ['127.0.0.1','127.9.8.7','0.0.0.0','169.254.1.1','224.0.0.1','::1','::','fe80::1','ff02::1']:
            with self.subTest(value=value),self.assertRaises(ValueError):self.policy.check(value,80)
    def test_ipv6_translation_and_zone_bypasses_denied(self):
        for value in ['::ffff:127.0.0.1','::ffff:1.1.1.1','64:ff9b::c0a8:5647','64:ff9b:1::1','2002:c0a8:5647::1','2001::1','fe80::1%wlan0']:
            with self.subTest(value=value),self.assertRaises(ValueError):self.policy.check(value,443)
    def test_management_and_nonweb_ports_denied_even_at_gateway(self):
        for port in [0,22,53,5150,8787,65535,True,'80']:
            with self.assertRaises(ValueError):self.policy.check('10.20.30.1',port)
    def test_expired_attempt_denied(self):
        self.now=200
        with self.assertRaisesRegex(ValueError,'expired'):self.policy.check('1.1.1.1',80)
    def test_no_ethernet_fallback_or_unbounded_context(self):
        for arguments in [dict(interface='eth0'),dict(deadline=500),dict(local_addresses=[]),dict(gateways=['127.0.0.1'])]:
            defaults=dict(interface='wlan0',gateways=['10.20.30.1'],local_addresses=['10.20.30.5'],deadline=200,clock=lambda:100);defaults.update(arguments)
            with self.assertRaises(ValueError):policy.AddressPolicy(**defaults)

class GateTests(unittest.TestCase):
    def setUp(self):
        PolicyTests.setUp(self);self.resolve=Mock(return_value=['1.1.1.1']);self.connection=Mock();self.connect=Mock(return_value=self.connection);self.selected=Mock(return_value=True)
        self.gate=policy.ConnectionGate(self.policy,resolve=self.resolve,connect=self.connect,selected=self.selected)
        self.request=policy.Request('CONNECT','login.example',443,b'',0)
    def test_opennds_dns_alias_and_rebinding_are_checked_before_connect(self):
        r=policy.Request('GET','status.client',2050,b'',0)
        self.resolve.return_value=['10.20.30.1'];self.gate.open(r)
        self.connect.assert_called_once_with('10.20.30.1',2050,'wlan0')
        self.resolve.return_value=['1.1.1.1']
        with self.assertRaises(ValueError):self.gate.open(r)
        self.assertEqual(self.connect.call_count,1)
    def test_literal_peer_bound_to_selected_wifi(self):
        self.assertIs(self.gate.open(self.request),self.connection);self.connect.assert_called_once_with('1.1.1.1',443,'wlan0')
    def test_dns_rebinding_rechecked_every_connection(self):
        self.resolve.side_effect=[['1.1.1.1'],['127.0.0.1']]
        self.gate.open(self.request)
        with self.assertRaises(ValueError):self.gate.open(self.request)
        self.assertEqual(self.connect.call_count,1)
    def test_mixed_safe_unsafe_answer_denied_before_connect(self):
        self.resolve.return_value=['1.1.1.1','192.168.123.71']
        with self.assertRaises(ValueError):self.gate.open(self.request)
        self.connect.assert_not_called()
    def test_dns_answer_count_bound(self):
        for answer in ([],['1.1.1.1']*17):
            self.resolve.return_value=answer
            with self.assertRaises(ValueError):self.gate.open(self.request)
        self.connect.assert_not_called()
    def test_network_switch_during_resolution_denied(self):
        self.selected.side_effect=[True,False]
        with self.assertRaisesRegex(ValueError,'selected-wifi'):self.gate.open(self.request)
        self.connect.assert_not_called()
    def test_network_switch_after_connect_closes_socket(self):
        self.selected.side_effect=[True,True,True,False]
        with self.assertRaisesRegex(ValueError,'selected-wifi'):self.gate.open(self.request)
        self.connection.close.assert_called_once()
    def test_expiry_during_connect_closes_socket(self):
        def connect(*_):self.now=200;return self.connection
        self.connect.side_effect=connect
        with self.assertRaisesRegex(ValueError,'expired'):self.gate.open(self.request)
        self.connection.close.assert_called_once()
    def test_no_unbound_socket_fallback(self):
        with patch.object(policy.socket,'SO_BINDTODEVICE',25,create=True),patch.object(policy.socket,'socket') as factory:
            connection=factory.return_value;connection.setsockopt.side_effect=PermissionError('binding denied')
            with self.assertRaises(PermissionError):policy.bound_socket('1.1.1.1','wlan0')
            connection.close.assert_called_once();self.assertEqual(factory.call_count,1)

if __name__=='__main__':unittest.main()
