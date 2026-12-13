import unittest
from policy import *

HOST='synthetic-frame.tail1234.ts.net'
ORIGIN='https://'+HOST
def prefs():return {'ssh':False,'accept-dns':False,'accept-routes':False,'shields-up':True}
def serve():return {'TCP':{'443':{'HTTPS':True}},'Web':{HOST+':443':{'Handlers':{'/':{'Proxy':TARGET}}}},'AllowFunnel':{HOST+':443':False}}
def status():return {'BackendState':'Running','Self':{'ID':'synthetic-node','Online':True,'DNSName':HOST+'.','TailscaleIPs':['100.80.1.2','fd7a:115c:a1e0::2']},'CertDomains':[HOST]}
class PolicyTests(unittest.TestCase):
 def test_personal_or_tagged_owner_node_accepted_without_forced_tags(self):self.assertEqual(confirmed_node(status(),'synthetic-node'),ORIGIN)
 def test_wrong_node_refused(self):
  with self.assertRaises(ValueError):confirmed_node(status(),'another-node')
 def test_missing_https_refused(self):
  value=status();value['CertDomains']=[]
  with self.assertRaises(ValueError):confirmed_node(value,'synthetic-node')
 def test_disconnected_refused(self):
  value=status();value['BackendState']='NeedsLogin'
  with self.assertRaises(ValueError):confirmed_node(value,'synthetic-node')
 def test_running_but_offline_node_not_claimed_ready(self):
  value=status();value['Self']['Online']=False
  with self.assertRaises(ValueError):confirmed_node(value,'synthetic-node')
 def test_hostname_injection_refused(self):
  for value in ('steve --ssh','../steve','STEVE','steve.local','steve\n'):
   with self.subTest(value=value),self.assertRaises(ValueError):login_command(value)
 def test_login_has_no_dns_route_or_ssh_privilege(self):
  cmd=login_command('steve');self.assertIn('--ssh=false',cmd);self.assertIn('--shields-up=true',cmd);self.assertIn('--accept-dns=false',cmd);self.assertIn('--accept-routes=false',cmd)
 def test_only_official_bounded_login_url(self):
  good='https://login.tailscale.com/a/synthetic123';self.assertEqual(login_url(good),good)
  for value in ('http://login.tailscale.com/a/synthetic123',good+'?token=secret',good+'#fragment','https://login.tailscale.com.evil.test/a/synthetic123','https://user@login.tailscale.com/a/synthetic123','https://login.tailscale.com:443/a/synthetic123'):
   self.assertIsNone(login_url(value))
 def test_origin_is_exact_private_dns_name(self):
  self.assertEqual(https_origin(HOST+'.'),ORIGIN)
  for value in ('steve.local','ts.net','a.ts.net','bad..tail.ts.net','https://'+HOST,HOST+':443',HOST+'/'):
   with self.subTest(value=value),self.assertRaises(ValueError):https_origin(value)
 def test_safe_preferences(self):validate_preferences(prefs(),paused=True)
 def test_dns_routes_ssh_exit_nodes_refused(self):
  for key,value in [('ssh',True),('accept-dns',True),('accept-routes',True),('advertise-routes',['10.0.0.0/8']),('advertise-exit-node',True),('exit-node','100.70.1.1')]:
   with self.subTest(key=key),self.assertRaises(ValueError):validate_preferences({**prefs(),key:value})
 def test_bool_lookalikes_refused(self):
  for value in ('false',0,None):
   with self.assertRaises(ValueError):validate_preferences({**prefs(),'ssh':value})
 def test_exact_private_serve(self):validate_serve(serve(),ORIGIN)
 def test_funnel_refused(self):
  value=serve();value['AllowFunnel'][HOST+':443']=True
  with self.assertRaises(ValueError):validate_serve(value,ORIGIN)
 def test_additional_listener_refused(self):
  value=serve();value['TCP']['22']={'TCPForward':'localhost:22'}
  with self.assertRaises(ValueError):validate_serve(value,ORIGIN)
 def test_wrong_proxy_refused(self):
  value=serve();value['Web'][HOST+':443']['Handlers']['/']['Proxy']='http://192.168.123.1'
  with self.assertRaises(ValueError):validate_serve(value,ORIGIN)
 def test_additional_virtual_service_refused(self):
  value=serve();value['Services']={'svc:other':{}}
  with self.assertRaises(ValueError):validate_serve(value,ORIGIN)
 def test_actions_require_exact_confirmation(self):
  for action in ('enable-web','disable-web','sign-out'):
   with self.assertRaises(ValueError):action_command(action,'yes')
 def test_web_target_is_fixed_and_no_public_command(self):
  self.assertEqual(action_command('enable-web','Enable'),[CLI,'serve','--bg','--https=443',TARGET])
  with self.assertRaises(ValueError):action_command('funnel','Enable')
 def test_account_confirmation_is_not_network_command(self):
  with self.assertRaises(ValueError):action_command('confirm-account','Connect')
 def test_pause_preserves_account_and_blocks_incoming(self):
  self.assertEqual(action_command('disable-web','Pause'),[CLI,'set','--shields-up=true','--ssh=false'])
 def test_incoming_never_enables_ssh(self):
  for enabled in (True,False):self.assertIn('--ssh=false',incoming_command(enabled))
  with self.assertRaises(ValueError):incoming_command(1)
 def test_only_real_tailscale_addresses_reported(self):
  value=status();value['Self']['TailscaleIPs']+=['192.168.123.1','1.1.1.1','::1','bad','100.80.1.2']
  self.assertEqual(addresses(value),['100.80.1.2','fd7a:115c:a1e0::2'])
if __name__=='__main__':unittest.main()
