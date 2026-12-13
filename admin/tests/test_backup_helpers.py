import hashlib,importlib.util,json,os,tarfile,tempfile,unittest
from pathlib import Path
class HelperSnapshotTests(unittest.TestCase):
 def test_portal_upload_and_launch_units_included_without_runtime_credentials(self):
  marker=self.root/'usr/lib/steve-firstboot/installation.json';marker.parent.mkdir(parents=True);marker.write_text('{}')
  for relative in ('usr/local/libexec/steve-network-portal/session_supervisor.py','usr/local/libexec/steve-upload-wifi/worker.py'):
   p=self.root/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'synthetic public code')
  targets=self.m.fixed_targets(self.root);names=[name for name,path in targets]
  self.assertEqual(len(names),len(set(names)))
  for name in ('helpers/steve-network-portal/session_supervisor.py','helpers/steve-network-portal/renderer-files.json',
    'helpers/steve-upload-wifi/ui.py','helpers/steve-upload-wifi/vendor/qrcodegen.py',
    'services/steve-wifi-button.service','services/steve-upload-wifi.socket','services/steve-wifi-session.service.d/zz-steve-portal.conf',
    'configuration/xorg.conf','markers/steve-portal-install-v1/installed'):
   self.assertIn(name,names)
  self.assertFalse(any('/run/' in str(path) or 'maintenance' in name or name.endswith('.key') for name,path in targets))
  for name,path in targets:
   path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'synthetic public code');path.chmod(0o644)
  self.m.snapshot(targets,self.dest,os.getuid(),os.getgid(),expected_owner=os.getuid())
  with tarfile.open(self.dest/'helpers.tar') as bundle:self.assertEqual(set(bundle.getnames()),set(names)|{'manifest.json'})
 def setUp(self):
  spec=importlib.util.spec_from_file_location('helpers',Path(__file__).parents[1]/'steve-backup-helpers.py');self.m=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.m)
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.source=self.root/'helper.py';self.source.write_bytes(b'fixed code');self.source.chmod(0o600);self.dest=self.root/'out';self.dest.mkdir()
 def snapshot(self):self.m.snapshot([('helpers/helper.py',self.source)],self.dest,os.getuid(),os.getgid(),expected_owner=os.getuid())
 def test_private_snapshot_preserves_source_permissions_and_checksums(self):
  self.snapshot();p=self.dest/'helpers.tar';self.assertEqual(p.stat().st_mode & 0o777,0o600);self.assertEqual(self.source.stat().st_mode & 0o777,0o600)
  with tarfile.open(p) as t:
   manifest=json.load(t.extractfile('manifest.json'));self.assertEqual(manifest['files']['helpers/helper.py']['sha256'],hashlib.sha256(b'fixed code').hexdigest());self.assertEqual(t.extractfile('helpers/helper.py').read(),b'fixed code')
 def test_symlink_and_writeable_helper_rejected(self):
  self.source.chmod(0o666)
  with self.assertRaises(ValueError):self.snapshot()
  self.source.unlink();self.source.symlink_to('/etc/passwd')
  with self.assertRaises(ValueError):self.snapshot()
  self.assertFalse((self.dest/'helpers.tar').exists())
 def test_wrong_owner_rejected(self):
  with self.assertRaises(ValueError):self.m.snapshot([('helper',self.source)],self.dest,os.getuid(),os.getgid(),expected_owner=os.getuid()+1)
 def test_clean_profile_captures_current_chooser_without_legacy_portal(self):
  marker=self.root/'usr/lib/steve-firstboot/installation.json';marker.parent.mkdir(parents=True);marker.write_text('{}')
  targets=self.m.fixed_targets(self.root)
  names={name for name,path in targets}
  self.assertIn('helpers/steve-wifi-pilot/consume_wifi_request.py',names)
  self.assertIn('helpers/steve-wifi-pilot/wifi_request.py',names)
  self.assertIn('helpers/steve-wifi-pilot/display_ready.py',names)
  self.assertNotIn('helpers/steve-portal-touch-test.py',names)
  for name,path in targets:
   path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'synthetic code');path.chmod(0o644)
  self.m.snapshot(targets,self.dest,os.getuid(),os.getgid(),expected_owner=os.getuid())
  with tarfile.open(self.dest/'helpers.tar') as bundle:self.assertEqual(set(bundle.getnames()),names|{'manifest.json'})
 def test_legacy_profile_and_marker_symlink_refusal(self):
  names={name for name,path in self.m.fixed_targets(self.root)}
  self.assertIn('helpers/steve-portal-touch-test.py',names)
  marker=self.root/'usr/lib/steve-firstboot/installation.json';marker.parent.mkdir(parents=True);marker.symlink_to(self.source)
  with self.assertRaises(ValueError):self.m.fixed_targets(self.root)
 def test_external_mount_code_included_when_storage_guard_installed(self):
  marker=self.root/'usr/lib/steve-firstboot/installation.json';marker.parent.mkdir(parents=True);marker.write_text('{}')
  guard=self.root/'usr/local/libexec/steve-backup-storage-guard.py';guard.parent.mkdir(parents=True);guard.write_bytes(b'synthetic guard')
  names={name for name,path in self.m.fixed_targets(self.root)}
  self.assertIn('helpers/steve-backup-storage-guard.py',names)
  self.assertIn('services/mnt-frameos.mount',names)
  self.assertIn('services/srv-frameos-steve5150-backups.mount',names)
 def test_touch_wake_code_and_schedule_dropin_are_recoverable(self):
  marker=self.root/'usr/lib/steve-firstboot/installation.json';marker.parent.mkdir(parents=True);marker.write_text('{}')
  listener=self.root/'usr/local/libexec/steve-touch-wake.py';listener.parent.mkdir(parents=True);listener.write_bytes(b'synthetic listener')
  names={name for name,path in self.m.fixed_targets(self.root)}
  self.assertIn('helpers/steve-touch-wake.py',names)
  self.assertIn('helpers/steve-touch-schedule.py',names)
  self.assertIn('helpers/steve-display-management/touch_wake.py',names)
  self.assertIn('services/steve-display-schedule.service.d/steve-touch-schedule.conf',names)
 def test_network_reset_code_is_included_but_private_baseline_is_not_code(self):
  marker=self.root/'usr/lib/steve-firstboot/installation.json';marker.parent.mkdir(parents=True);marker.write_text('{}')
  control=self.root/'usr/local/libexec/steve-network-recovery/reset_control.py';control.parent.mkdir(parents=True);control.write_bytes(b'synthetic reset controller')
  names={name for name,path in self.m.fixed_targets(self.root)}
  self.assertIn('helpers/steve-network-recovery/backup_export.py',names)
  self.assertIn('helpers/steve-wifi-pilot/chooser-recovery.py',names)
  self.assertIn('services/NetworkManager.service.d/steve-network-reset.conf',names)
  self.assertFalse(any('baseline-settings' in name or 'network-baseline.tar' in name for name in names))
