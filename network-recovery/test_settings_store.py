import importlib.util,json,os,tempfile,unittest
from pathlib import Path

spec=importlib.util.spec_from_file_location('network_settings_store',Path(__file__).with_name('settings_store.py'))
store=importlib.util.module_from_spec(spec);spec.loader.exec_module(store)

class StoreTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.base=Path(self.temp.name)
  self.root=self.base/'root';self.root.mkdir();self.private=self.base/'private';self.private.mkdir(mode=0o700);self.owner=os.getuid()
  for name in (*store.TREES,'var/lib/NetworkManager'):(self.root/name).mkdir(parents=True,exist_ok=True)
  self.profile=self.root/'etc/NetworkManager/system-connections/Owner network.nmconnection';self.profile.write_bytes(b'[connection]\nuuid=11111111-2222-3333-4444-555555555555\n[secret]\npsk=synthetic-only\n');self.profile.chmod(0o600)
  (self.root/'etc/network/interfaces').write_bytes(b'auto lo\niface lo inet loopback\n')
  (self.root/'etc/resolv.conf').symlink_to('/run/NetworkManager/resolv.conf')
  self.snapshot=self.private/'baseline'
 def capture(self,**kwargs):return store.capture(self.snapshot,root=self.root,owner=self.owner,baseline=True,**kwargs)
 def test_roundtrip_restores_private_profiles_and_removes_only_managed_extras(self):
  original=self.profile.read_bytes();self.capture();self.profile.write_bytes(b'BROKEN')
  extra=self.profile.parent/'added.nmconnection';extra.write_bytes(b'NEW');extra.chmod(0o600)
  untouched=self.root/'photo.jpg';untouched.write_bytes(b'PHOTO')
  store.restore(self.snapshot,root=self.root,owner=self.owner)
  self.assertEqual(self.profile.read_bytes(),original);self.assertFalse(extra.exists());self.assertEqual(untouched.read_bytes(),b'PHOTO');self.assertEqual(os.readlink(self.root/'etc/resolv.conf'),'/run/NetworkManager/resolv.conf')
  self.assertTrue(all(p.stat().st_mode&0o777==0o600 for p in self.snapshot.iterdir()))
 def test_snapshot_never_follows_profile_link_or_linked_tree(self):
  self.profile.unlink();self.profile.symlink_to(self.root/'etc/network/interfaces')
  with self.assertRaises(ValueError):self.capture()
 def test_foreign_owner_and_shared_profile_modes_refused(self):
  self.profile.chmod(0o644)
  with self.assertRaises(ValueError):self.capture()
 def test_corrupt_blob_rejected_before_destination_change(self):
  self.capture();blob=next(self.snapshot.glob('*.bin'));blob.write_bytes(b'CORRUPTED')
  self.profile.write_bytes(b'CURRENT')
  with self.assertRaises(ValueError):store.restore(self.snapshot,root=self.root,owner=self.owner)
  self.assertEqual(self.profile.read_bytes(),b'CURRENT')
 def test_manifest_path_escape_and_duplicate_blob_refused(self):
  self.capture();p=self.snapshot/'manifest.json';m=json.loads(p.read_bytes());value=next(v for v in m['objects'].values() if v['kind']=='file');m['objects']['etc/../private-secret']=value;p.write_text(json.dumps(m))
  with self.assertRaises(ValueError):store.validate(self.snapshot,owner=self.owner)
 def test_baseline_rejects_arbitrary_resolver_link_but_checkpoint_preserves_it(self):
  p=self.root/'etc/resolv.conf';p.unlink();p.symlink_to('/private/unknown')
  with self.assertRaises(ValueError):self.capture()
  checkpoint=self.private/'checkpoint';store.capture(checkpoint,root=self.root,owner=self.owner,baseline=False)
  self.assertEqual(store.validate(checkpoint,owner=self.owner)['objects']['etc/resolv.conf']['target'],'/private/unknown')
 def test_size_limit_and_existing_destination_refused(self):
  self.capture()
  with self.assertRaises(ValueError):self.capture()
  self.assertEqual(store.validate(self.snapshot,owner=self.owner)['version'],1)
 def test_oversized_config_refused_before_any_system_change(self):
  from unittest.mock import patch
  before=self.profile.read_bytes()
  with patch.object(store,'MAX_BYTES',32):
   with self.assertRaises(ValueError):self.capture()
  self.assertEqual(self.profile.read_bytes(),before)
 def test_no_network_or_operational_identity_in_allowlist(self):
  for name in ['etc/machine-id','etc/ssh/ssh_host_ed25519_key','srv/assets/photo.jpg','srv/frameos/state/app/settings.json','var/lib/NetworkManager/secret_key','etc/NetworkManager/conf.d/../../escape']:
   self.assertFalse(store.allowed(name))

if __name__=='__main__':unittest.main()
