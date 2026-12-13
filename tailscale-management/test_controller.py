import copy
import unittest
import subprocess
from controller import Controller
from policy import TARGET
from test_policy import HOST,ORIGIN,prefs,serve,status

class IO:
 def __init__(self):
  self.node=status();self.saved=None;self.prefs=prefs();self.serve={};self.events=[];self.pending=False;self.ready=False;self.fail_ready=False
 def verify_code(self):self.events.append('verify')
 def node_status(self):return copy.deepcopy(self.node)
 def approval(self):return copy.deepcopy(self.saved)
 def account_label(self,value):return 'owner@example.invalid'
 def preferences(self):return copy.deepcopy(self.prefs)
 def serve_configuration(self):return copy.deepcopy(self.serve)
 def remote_ready(self):return self.ready and not self.fail_ready
 def login_pending(self):return self.pending
 def ensure_daemon(self):self.events.append('daemon')
 def start_login(self):self.pending=True;self.events.append('login')
 def cancel_login(self):self.pending=False;self.events.append('cancel')
 def save_approval(self,value):self.saved=copy.deepcopy(value);self.events.append('save')
 def clear_approval(self):self.saved=None;self.events.append('clear')
 def stop_remote(self):self.ready=False;self.events.append('stop-remote')
 def stop_managed_serve(self,origin):self.serve={};self.events.append('stop-managed-serve')
 def install_remote(self,origin):assert origin==ORIGIN;self.ready=True;self.events.append('install-remote')
 def command(self,args):
  self.events.append(tuple(args))
  if args[1]=='set':self.prefs['shields-up']='--shields-up=true' in args
  elif args[1]=='serve':self.serve=serve()
  elif args[1]=='logout':self.node={'BackendState':'NeedsLogin'}

class ControllerTests(unittest.TestCase):
 def setUp(self):self.io=IO();self.c=Controller(self.io)
 def confirm(self):return self.c.perform({'action':'confirm-account','confirmation':'Connect','nodeId':'synthetic-node'})
 def enable(self):return self.c.perform({'action':'enable-web','confirmation':'Enable'})
 def test_owner_confirms_before_any_incoming_access(self):
  self.confirm();self.assertTrue(self.io.prefs['shields-up']);self.assertFalse(self.io.saved['webEnabled']);self.assertNotIn('install-remote',self.io.events)
 def test_unconfirmed_enable_refused_without_effect(self):
  with self.assertRaises(ValueError):self.enable()
  self.assertNotIn('install-remote',self.io.events)
 def test_account_switch_between_screen_and_confirmation_refused(self):
  with self.assertRaises(ValueError):self.c.perform({'action':'confirm-account','confirmation':'Connect','nodeId':'different-node'})
  self.assertIsNone(self.io.saved)
 def test_public_status_contains_no_account_or_login_secret(self):
  self.io.pending=True;self.io.node['AuthURL']='https://login.tailscale.com/a/synthetic123'
  value=self.c.status();self.assertNotIn('accountLabel',value);self.assertIsNone(value['loginUrl']);self.assertNotIn('nodeId',value)
 def test_owner_status_has_account_confirmation_identity(self):
  value=self.c.status(owner=True);self.assertEqual(value['nodeId'],'synthetic-node');self.assertEqual(value['accountLabel'],'owner@example.invalid')
 def test_private_auth_url_requires_pending_local_flow(self):
  self.io.node={'BackendState':'NeedsLogin','AuthURL':'https://login.tailscale.com/a/synthetic123'}
  self.assertIsNone(self.c.status(owner=True)['loginUrl']);self.io.pending=True
  self.assertIsNotNone(self.c.status(owner=True)['loginUrl']);self.assertIsNone(self.c.status()['loginUrl'])
 def test_confirmed_private_web_enabled_after_all_gates(self):
  self.confirm();value=self.enable();self.assertTrue(value['webEnabled']);self.assertEqual(value['url'],ORIGIN);self.assertFalse(self.io.prefs['shields-up']);self.assertFalse(self.io.prefs['ssh'])
 def test_failed_web_start_pauses_and_preserves_account(self):
  self.confirm();self.io.fail_ready=True
  with self.assertRaises(ValueError):self.enable()
  self.assertTrue(self.io.prefs['shields-up']);self.assertFalse(self.io.saved['webEnabled']);self.assertEqual(self.io.saved['nodeId'],'synthetic-node')
 def test_foreign_serve_config_not_reset_or_overwritten(self):
  self.confirm();self.io.serve={'TCP':{'22':{'TCPForward':'localhost:22'}}}
  with self.assertRaises(ValueError):self.enable()
  self.assertNotIn('install-remote',self.io.events);self.assertIn('22',self.io.serve['TCP'])
 def test_public_funnel_refused(self):
  self.confirm();self.io.serve=serve();self.io.serve['AllowFunnel'][HOST+':443']=True
  with self.assertRaises(ValueError):self.enable()
  self.assertTrue(self.io.prefs['shields-up'])
 def test_pause_does_not_log_out(self):
  self.confirm();self.enable();value=self.c.perform({'action':'disable-web','confirmation':'Pause'})
  self.assertEqual(value['state'],'paused');self.assertIsNotNone(self.io.saved);self.assertEqual(self.io.node['BackendState'],'Running')
 def test_logout_explicit_and_local_data_untouched(self):
  self.confirm();self.c.perform({'action':'sign-out','confirmation':'Sign out'})
  self.assertIsNone(self.io.saved);self.assertEqual(self.io.node['BackendState'],'NeedsLogin');self.assertTrue(self.io.prefs['shields-up'])
 def test_existing_account_not_replaced_by_sign_in(self):
  self.c.perform({'action':'begin-login','confirmation':'Sign in'});self.assertNotIn('login',self.io.events);self.assertEqual(self.io.node['BackendState'],'Running')
 def test_node_change_cannot_use_previous_approval(self):
  self.confirm();self.io.node['Self']['ID']='another-node'
  with self.assertRaises(ValueError):self.enable()
  self.assertTrue(self.io.prefs['shields-up'])
 def test_https_consent_is_required(self):
  self.confirm();self.io.node['CertDomains']=[];self.assertEqual(self.c.status()['state'],'https-setup-required')
  with self.assertRaises(ValueError):self.enable()
 def test_extra_arguments_or_weak_confirmation_rejected(self):
  for value in ({'action':'sign-out','confirmation':'yes'},{'action':'enable-web','confirmation':'Enable','target':'http://router'}):
   with self.assertRaises(ValueError):self.c.perform(value)
  self.assertEqual(self.io.events,[])
 def test_status_timeout_is_unavailable_without_private_provider_output(self):
  def timeout():raise subprocess.TimeoutExpired(['tailscale','status'],1,output='private provider URL')
  self.io.node_status=timeout
  value=self.c.status(owner=True);self.assertEqual(value['state'],'unavailable');self.assertIsNone(value['loginUrl']);self.assertNotIn('accountLabel',value)
 def test_device_admin_approval_is_not_a_new_signin(self):
  self.io.node={'BackendState':'NeedsMachineAuth'};self.io.pending=True
  self.assertEqual(self.c.status(owner=True)['state'],'device-approval-required')
 def test_offline_node_is_not_reported_connected(self):
  self.io.node['Self']['Online']=False
  value=self.c.status();self.assertEqual(value['state'],'disconnected');self.assertFalse(value['connected'])
  with self.assertRaises(ValueError):self.confirm()
  self.assertIsNone(self.io.saved)
 def test_failed_pause_is_not_reported_as_successful_pause(self):
  self.confirm();self.enable();self.io.saved['webEnabled']=False
  value=self.c.status();self.assertEqual(value['state'],'pause-pending');self.assertFalse(value['canEnable']);self.assertFalse(value['webEnabled'])
 def test_missing_web_process_has_explicit_retry_status(self):
  self.confirm();self.enable();self.io.ready=False
  value=self.c.status();self.assertEqual(value['state'],'web-unavailable');self.assertTrue(value['canEnable'])
if __name__=='__main__':unittest.main()
