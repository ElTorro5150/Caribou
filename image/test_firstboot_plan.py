import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).parent))
import test_bootstrap_config as fixtures
import firstboot_plan

@unittest.skipUnless(os.name=='posix' and getattr(os,'geteuid',lambda:-1)()==0,'Root-only synthetic ownership integration')
class SyntheticProvisioningPlan(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        for part in ('etc/NetworkManager/system-connections','home/sonic/.ssh',
                     'srv/frameos/releases/source-d553cc9a','srv/frameos/state/frameos','srv/frameos/steve5150','var/lib/steve-firstboot'):
            (self.root/part).mkdir(parents=True,exist_ok=True)
        (self.root/'var/lib/steve-firstboot').chmod(0o700)
        (self.root/'etc/shadow').write_text('root:!:1:0:99999:7:::\nsonic:!:1:0:99999:7:::\n')
        (self.root/'etc/shadow').chmod(0o640)
        value=fixtures.PrivateSetupValidation().fixture()
        self.raw=json.dumps(value).encode()
        self.frame=self.root/'srv/frameos/state/frameos/frame.json'

    def test_current_image_enrollment_is_bound_to_transaction_profile_and_replayed(self):
        import base64
        import hashlib
        profile = self.root/'profile/frameos-build-profile.json'
        profile.parent.mkdir()
        profile.write_bytes((Path(__file__).parent/'frameos-build-profile.json').read_bytes())
        (profile.parent/'current-features.json').write_text('{"schema":1}')
        state = self.root/'var/lib/steve-network-reset'
        state.mkdir(mode=0o700)
        self.assertEqual(firstboot_plan.prepare(self.root,self.raw,profile_path=profile),'committed')
        enrollment = json.loads((state/'enrollment.json').read_bytes())
        initial = (self.root/'etc/NetworkManager/system-connections/steve-owner.nmconnection').read_bytes()
        self.assertEqual(enrollment['ownerProfileSha256'],hashlib.sha256(initial).hexdigest())
        self.assertIn(enrollment['wifiUuid'].encode(),initial)
        self.assertEqual((state/'enrollment.json').stat().st_mode&0o777,0o600)
        first = (state/'enrollment.json').read_bytes()
        self.assertEqual(firstboot_plan.prepare(self.root,self.raw,profile_path=profile),'already-committed')
        self.assertEqual((state/'enrollment.json').read_bytes(),first)

    def test_fresh_files_secrets_and_retry_identity(self):
        self.assertEqual(firstboot_plan.prepare(self.root,self.raw),'committed')
        frame=json.loads(self.frame.read_text())
        self.assertGreaterEqual(len(frame['frameAccessKey']),40)
        self.assertEqual(frame['bindHost'],'127.0.0.1')
        self.assertFalse(frame['frameAdminAuth']['enabled'])
        self.assertEqual(self.frame.stat().st_uid,1000)
        self.assertEqual(self.frame.stat().st_mode&0o777,0o600)
        self.assertEqual(firstboot_plan.prepare(self.root,self.raw),'already-committed')
        self.assertEqual(json.loads(self.frame.read_text())['frameAccessKey'],frame['frameAccessKey'])
        self.assertNotIn('owner@example.invalid',(self.root/'home/sonic/.ssh/authorized_keys').read_text())

    def test_failure_restores_locked_account_and_absent_files(self):
        def fail(index):
            if index==3: raise OSError('injected')
        with self.assertRaisesRegex(RuntimeError,'rolled-back'):
            firstboot_plan.prepare(self.root,self.raw,fault=fail)
        self.assertIn('sonic:!:',(self.root/'etc/shadow').read_text())
        self.assertFalse(self.frame.exists())
        self.assertEqual(firstboot_plan.prepare(self.root,self.raw),'committed')

    def test_large_clean_scene_template_uses_unique_hostname_and_durable_replay(self):
        profile=self.root/'profile/frameos-build-profile.json'
        profile.parent.mkdir()
        profile.write_bytes(Path(__file__).with_name('frameos-build-profile.json').read_bytes())
        scenes=[{'id':'synthetic-'+str(i),'nodes':[],'origin':'@@STEVE_ORIGIN@@'} for i in range(9)]
        scenes[0]['largeSyntheticApp']='x'*80000
        profile.with_name('scenes-template.json').write_text(json.dumps(scenes))
        self.assertEqual(firstboot_plan.prepare(self.root,self.raw,profile_path=profile),'committed')
        generated=(self.root/'srv/frameos/releases/source-d553cc9a/scenes.json').read_text()
        self.assertIn('https://family-frame.local:5150',generated)
        self.assertNotIn('@@STEVE_ORIGIN@@',generated)
        self.assertNotIn('defaultSceneId',json.loads(self.frame.read_text()))
        self.assertEqual(firstboot_plan.prepare(self.root,self.raw,profile_path=profile),'already-committed')
        self.assertEqual((self.root/'srv/frameos/releases/source-d553cc9a/scenes.json').read_text(),generated)

if __name__=='__main__': unittest.main()
