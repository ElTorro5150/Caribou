import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,MagicMock
from types import SimpleNamespace
import stat

import linux_io
from linux_io import LinuxIO,atomic,read
from policy import CLI,incoming_command
from test_policy import ORIGIN,HOST


class ReadinessTests(unittest.TestCase):
 def setUp(self):
  self.io=object.__new__(LinuxIO)
  self.socket=MagicMock();self.socket.exists.return_value=True;self.socket.is_symlink.return_value=False
  self.socket.lstat.return_value=SimpleNamespace(st_mode=stat.S_IFSOCK|0o666,st_uid=0)
  change=patch.object(linux_io,'DAEMON_SOCKET',self.socket);change.start();self.addCleanup(change.stop)
  change=patch.object(linux_io,'trusted_directory');change.start();self.addCleanup(change.stop)
 def test_absent_daemon_is_signin_ready_without_starting_it(self):
  self.socket.exists.return_value=False;self.io.run=lambda *a,**k:self.fail('inactive daemon status must not execute a command')
  self.assertEqual(self.io.node_status()['BackendState'],'NoState')
 def test_untrusted_socket_not_contacted(self):
  self.socket.lstat.return_value=SimpleNamespace(st_mode=stat.S_IFSOCK|0o666,st_uid=1000)
  self.io.run=lambda *a,**k:self.fail('untrusted daemon contacted')
  with self.assertRaises(ValueError):self.io.node_status()
 def test_commands_have_no_arbitrary_target_or_executable(self):
  calls=[];self.io.run=lambda args,timeout=12:calls.append(args)
  self.io.command(incoming_command(True));self.assertEqual(len(calls),1)
  for args in (['/bin/sh','-c','anything'],[CLI,'funnel','443'],[CLI,'serve','--bg','http://router']):
   with self.assertRaises(ValueError):self.io.command(args)
  self.assertEqual(len(calls),1)
 def test_status_discards_other_tailnet_members(self):
  raw={'BackendState':'Running','Self':{'ID':'synthetic','UserID':1,'DNSName':HOST+'.','TailscaleIPs':[]},'User':{'1':{'LoginName':'owner@example.invalid'},'2':{'LoginName':'other@example.invalid'}},'Peer':{'secret-peer':{'HostName':'not-exported'}}}
  self.io.run=lambda *args,**kwargs:json.dumps(raw)
  value=self.io.node_status();self.assertNotIn('Peer',value);self.assertNotIn('User',value);self.assertEqual(value['_OwnerLogin'],'owner@example.invalid')
 def test_malformed_status_refused(self):
  self.io.run=lambda *args,**kwargs:'[]'
  with self.assertRaises(ValueError):self.io.node_status()
 def test_account_label_cannot_inject_display_controls(self):self.assertEqual(self.io.account_label({'_OwnerLogin':'owner\nsecret'}),'Signed-in Tailscale account')
 def test_web_health_requires_unauthenticated_api_denial(self):
  for api_status,expected in ((401,True),(200,False)):
   class Response:
    def __init__(self,status):self.status=status
    def read(self,limit):return b''
   class Connection:
    closed=False
    def __init__(self,*args,**kwargs):self.count=0
    def request(self,*args):pass
    def getresponse(self):self.count+=1;return Response(200 if self.count==1 else api_status)
    def close(self):self.closed=True
   with patch('linux_io.http.client.HTTPConnection',Connection):self.assertEqual(self.io.remote_ready(),expected)
 def test_initial_web_readiness_allows_bounded_slow_start(self):
  ready=iter((False,False,True));self.io.remote_ready=lambda:next(ready)
  with patch('linux_io.time.sleep') as sleep:self.io.wait_remote_ready()
  self.assertEqual(sleep.call_count,2)
 def test_unready_web_start_has_finite_deadline(self):
  self.io.remote_ready=lambda:False
  with patch('linux_io.time.monotonic',side_effect=(0,21)):
   with self.assertRaisesRegex(ValueError,'deadline'):self.io.wait_remote_ready()


@unittest.skipUnless(hasattr(os,'geteuid') and os.geteuid()==0,'isolated Linux root filesystem tests')
class RootFileTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='steve-tailnet-io-',dir='/run');self.addCleanup(self.temp.cleanup);self.base=Path(self.temp.name)
  self.public=self.base/'public';self.public.mkdir(mode=0o755)
  self.config=self.public/'remote.json';self.change=patch.object(linux_io,'REMOTE_CONFIG',self.config);self.change.start();self.addCleanup(self.change.stop)
  self.io=LinuxIO(self.base/'private');self.calls=[];self.io.run=lambda args,timeout=12:self.calls.append(args) or '';self.io.remote_ready=lambda:True
 def test_backup_operation_excludes_account_mutations(self):
  backup=self.base/'backup';backup.mkdir(mode=0o700)
  with patch.object(linux_io,'BACKUP_STATE',backup):
   with self.io.operation():
    with self.assertRaisesRegex(ValueError,'busy'):
     with self.io.operation():self.fail('concurrent operation admitted')
   with self.io.operation():pass
 def test_backup_lock_symlink_refused(self):
  backup=self.base/'backup';backup.mkdir(mode=0o700)
  target=self.base/'untouched';target.write_bytes(b'unchanged');(backup/'operation.lock').symlink_to(target)
  with patch.object(linux_io,'BACKUP_STATE',backup):
   with self.assertRaises(OSError):
    with self.io.operation():self.fail('symlink admitted')
  self.assertEqual(target.read_bytes(),b'unchanged')
 def test_explicit_owner_signin_unmasks_only_exact_vendor_guard(self):
  provisioned=self.base/'provisioned';provisioned.write_bytes(b'ready')
  vendor=self.base/'vendor.service';vendor.write_bytes(b'synthetic unit');vendor.chmod(0o444)
  mask=self.base/'daemon.service';mask.symlink_to('/dev/null')
  with patch.object(linux_io,'PROVISIONED',provisioned),patch.object(linux_io,'DAEMON_UNIT',vendor),patch.object(linux_io,'DAEMON_MASK',mask),patch.object(linux_io,'DAEMON_UNIT_SHA256',hashlib.sha256(vendor.read_bytes()).hexdigest()):
   self.io.ensure_daemon()
   self.assertEqual(self.calls,[['/usr/bin/systemctl','unmask','tailscaled.service'],['/usr/bin/systemctl','enable','--now','tailscaled.service']])
   self.calls.clear();mask.unlink();mask.symlink_to('/unexpected')
   with self.assertRaises(ValueError):self.io.ensure_daemon()
   self.assertEqual(self.calls,[])
 def test_missing_provisioning_never_unmasks_or_starts(self):
  with patch.object(linux_io,'PROVISIONED',self.base/'absent'):
   with self.assertRaises(ValueError):self.io.ensure_daemon()
  self.assertEqual(self.calls,[])
 def test_approval_private_and_bool_schema_refused(self):
  value={'schema':1,'nodeId':'synthetic-node','origin':ORIGIN,'webEnabled':False};self.io.save_approval(value)
  self.assertEqual(self.io.approval(),value);self.assertEqual((self.io.state/'approval.json').stat().st_mode&0o777,0o600)
  atomic(self.io.state/'approval.json',json.dumps({**value,'schema':True}).encode())
  with self.assertRaises(ValueError):self.io.approval()
 def test_managed_origin_published_without_account_secrets(self):
  self.io.install_remote(ORIGIN)
  self.assertEqual(json.loads(self.config.read_bytes()),{'version':1,'origin':ORIGIN});self.assertEqual(self.config.stat().st_mode&0o777,0o644)
  self.assertTrue(self.config.with_name('enabled').exists());self.assertIn(['/usr/bin/systemctl','enable','--now','steve5150-tailnet.service'],self.calls)
 def test_unknown_existing_remote_config_retained(self):
  atomic(self.config,b'unknown owner configuration',0o644)
  with self.assertRaisesRegex(ValueError,'owner review'):self.io.install_remote(ORIGIN)
  self.assertEqual(self.config.read_bytes(),b'unknown owner configuration');self.assertEqual(self.calls,[])
 def test_pending_config_publication_admitted_only_by_exact_hash(self):
  content=(json.dumps({'version':1,'origin':ORIGIN})+'\n').encode();atomic(self.config,content,0o644)
  atomic(self.io.state/'managed-config.json',json.dumps({'sha256':None,'pendingSha256':hashlib.sha256(content).hexdigest()}).encode())
  self.io.install_remote(ORIGIN)
  self.assertEqual(json.loads((self.io.state/'managed-config.json').read_bytes()),{'sha256':hashlib.sha256(content).hexdigest()})
 def test_changed_managed_file_not_overwritten(self):
  self.io.install_remote(ORIGIN);atomic(self.config,b'unknown changed configuration',0o644)
  with self.assertRaisesRegex(ValueError,'configuration changed'):self.io.install_remote(ORIGIN)
  self.assertEqual(self.config.read_bytes(),b'unknown changed configuration')
 def test_pause_marker_removed_even_when_service_control_fails(self):
  self.io.install_remote(ORIGIN)
  def fail(*args,**kwargs):raise ValueError('synthetic service failure')
  self.io.run=fail
  with self.assertRaises(ValueError):self.io.stop_remote()
  self.assertFalse(self.config.with_name('enabled').exists())
 def test_symlink_private_state_refused(self):
  link=self.base/'linked';link.symlink_to(self.io.state,target_is_directory=True)
  with self.assertRaises(ValueError):LinuxIO(link)
 def test_writable_state_refused(self):
  self.io.state.chmod(0o777)
  with self.assertRaises(ValueError):LinuxIO(self.io.state)
 def test_logout_retains_previous_approval(self):
  value={'schema':1,'nodeId':'synthetic-node','origin':ORIGIN,'webEnabled':False};self.io.save_approval(value);self.io.clear_approval()
  self.assertIsNone(self.io.approval());saved=list(self.io.state.glob('signed-out-*.json'));self.assertEqual(len(saved),1);self.assertEqual(json.loads(saved[0].read_bytes()),value)
if __name__=='__main__':unittest.main()
