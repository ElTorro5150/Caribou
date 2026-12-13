import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).parent))
import firstboot_consumer as consumer
import setup_media
import test_bootstrap_config as fixtures


class SetupDeviceSelection(unittest.TestCase):
    def fixture(self):
        return {'blockdevices':[{'name':'/dev/sda','type':'disk','tran':'usb','children':[
            {'name':'/dev/sda1','type':'part','label':'STEVESETUP','fstype':'vfat','mountpoints':[None]}]}]}

    def test_usb_inheritance_and_fixed_label(self):
        self.assertEqual(setup_media.select_device(json.dumps(self.fixture())),('/dev/sda1','vfat'))

    def test_missing_duplicate_mounted_non_usb_and_wrong_fs_refuse(self):
        samples=[{'blockdevices':[]}]
        value=self.fixture(); value['blockdevices']*=2; samples.append(value)
        value=self.fixture(); value['blockdevices'][0]['tran']='mmc'; samples.append(value)
        value=self.fixture(); value['blockdevices'][0]['children'][0]['mountpoints']=['/media/other']; samples.append(value)
        value=self.fixture(); value['blockdevices'][0]['children'][0]['fstype']='ext4'; samples.append(value)
        value=self.fixture(); value['blockdevices'][0]['children'][0]['name']='/dev/mapper/owner'; samples.append(value)
        for value in samples:
            with self.assertRaises(ValueError): setup_media.select_device(json.dumps(value))


@unittest.skipUnless(os.name=='posix' and getattr(os,'geteuid',lambda:-1)()==0,'Root synthetic provisioning')
class ConsumerLifecycle(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        for part in ('etc/NetworkManager/system-connections','etc/ssh','home/sonic/.ssh',
                     'srv/frameos/releases/source-d553cc9a','srv/frameos/state/frameos','srv/frameos/steve5150','var/lib/steve-firstboot',
                     'usr/lib/steve-firstboot','run'):
            (self.root/part).mkdir(parents=True,exist_ok=True)
        (self.root/'var/lib/steve-firstboot').chmod(0o700)
        shadow=self.root/'etc/shadow'; shadow.write_text('root:!:1:0:99999:7:::\nsonic:!:1:0:99999:7:::\n'); shadow.chmod(0o640)
        inventory={}
        for name in consumer.REQUIRED:
            file=self.root/name; file.parent.mkdir(parents=True,exist_ok=True)
            file.write_bytes(b'synthetic installation placeholder, not a runnable service\n')
            file.chmod(0o644)
            inventory[name]=hashlib.sha256(file.read_bytes()).hexdigest()
        for unit in consumer.GATED_UNITS:
            name='etc/systemd/system/'+unit+'.service.d/steve-firstboot.conf'
            file=self.root/name; file.write_bytes(consumer.GATE_BYTES)
            inventory[name]=hashlib.sha256(file.read_bytes()).hexdigest()
        for name,data in {
            'frameos-build-profile.json':Path(__file__).with_name('frameos-build-profile.json').read_bytes(),
            'scenes-template.json':json.dumps([{'id':'synthetic-scene-'+str(i),'nodes':[],'label':'@@STEVE_ORIGIN@@'} for i in range(9)]).encode(),
        }.items():
            relative='usr/lib/steve-firstboot/'+name
            (self.root/relative).write_bytes(data)
            inventory[relative]=hashlib.sha256(data).hexdigest()
        marker=json.dumps({'version':3,'transport':'unix-socket',
            'helperSha256':inventory['usr/local/libexec/steve-system-control.py'],
            'brokerSha256':inventory['usr/local/libexec/steve-system-broker.py']}).encode()
        (self.root/'etc/steve-system-control.json').write_bytes(marker)
        inventory['etc/steve-system-control.json']=hashlib.sha256(marker).hexdigest()
        manifest=self.root/consumer.MANIFEST
        manifest.write_text(json.dumps({'schema':1,'files':inventory})); manifest.chmod(0o600)
        self.raw=json.dumps(fixtures.PrivateSetupValidation().fixture()).encode()

    def test_complete_then_normal_owner_changes_not_overwritten(self):
        self.assertEqual(consumer.provision(self.root,self.raw),'provisioned')
        private=self.root/'etc/ssh/ssh_host_ed25519_key'
        first=private.read_bytes()
        self.assertEqual(private.stat().st_mode&0o777,0o600)
        scenes=(self.root/'srv/frameos/releases/source-d553cc9a/scenes.json').read_text()
        self.assertIn('https://family-frame.local:5150',scenes)
        self.assertNotIn('@@STEVE_ORIGIN@@',scenes)
        frame=self.root/'srv/frameos/state/frameos/frame.json'
        frame.write_text('owner later settings')
        self.assertEqual(consumer.provision(self.root,b'not-required-after-completion'),'already-provisioned')
        self.assertEqual(frame.read_text(),'owner later settings')
        self.assertEqual(private.read_bytes(),first)

    def test_complete_public_nine_scene_template_provisions_and_preserves_inventory(self):
        from assemble_scenes import assemble
        template = self.root/'usr/lib/steve-firstboot/scenes-template.json'
        template.write_bytes(assemble(Path(__file__).resolve().parents[1]/'scenes'))
        manifest = self.root/consumer.MANIFEST
        value = json.loads(manifest.read_bytes())
        value['files']['usr/lib/steve-firstboot/scenes-template.json'] = hashlib.sha256(template.read_bytes()).hexdigest()
        manifest.write_text(json.dumps(value))
        self.assertEqual(consumer.provision(self.root,self.raw),'provisioned')
        scenes = json.loads((self.root/'srv/frameos/releases/source-d553cc9a/scenes.json').read_bytes())
        self.assertEqual(len(scenes),9)
        self.assertEqual(len({scene['id'] for scene in scenes}),9)
        self.assertIn('51505150-5150-4515-8515-4241434b5550',{scene['id'] for scene in scenes})

    def test_wrong_scene_count_and_duplicate_scene_ids_refused_before_private_writes(self):
        template = self.root/'usr/lib/steve-firstboot/scenes-template.json'
        original = json.loads(template.read_bytes())
        for scenes in (original[:-1], [original[0]]*9):
            template.write_text(json.dumps(scenes))
            manifest = self.root/consumer.MANIFEST
            value = json.loads(manifest.read_bytes())
            value['files']['usr/lib/steve-firstboot/scenes-template.json'] = hashlib.sha256(template.read_bytes()).hexdigest()
            manifest.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError,'invalid-clean-scenes'):
                consumer.provision(self.root,self.raw)
            self.assertFalse((self.root/consumer.JOURNAL).exists())
            self.assertFalse((self.root/consumer.DONE).exists())

    def test_write_failure_rolls_back_and_keeps_completion_absent(self):
        def fail(index):
            if index==8: raise OSError('synthetic write failure')
        with self.assertRaises(RuntimeError): consumer.provision(self.root,self.raw,fault=fail)
        self.assertFalse((self.root/consumer.DONE).exists())
        self.assertFalse((self.root/'etc/ssh/ssh_host_ed25519_key').exists())
        self.assertIn('sonic:!:',(self.root/'etc/shadow').read_text())
        self.assertEqual(consumer.provision(self.root,self.raw),'provisioned')

    def test_interruption_replays_the_same_journal_host_identity(self):
        class Interrupted(BaseException): pass
        def fail(index):
            if index==8: raise Interrupted()
        with self.assertRaises(Interrupted): consumer.provision(self.root,self.raw,fault=fail)
        first=(self.root/'etc/ssh/ssh_host_ed25519_key').read_bytes()
        self.assertFalse((self.root/consumer.DONE).exists())
        self.assertEqual(consumer.provision(self.root,self.raw),'provisioned')
        self.assertEqual((self.root/'etc/ssh/ssh_host_ed25519_key').read_bytes(),first)

    def test_tampered_artifact_blocks_before_files(self):
        path=self.root/'usr/local/libexec/steve-system-broker.py'
        path.write_text('tampered')
        with self.assertRaisesRegex(ValueError,'artifact-mismatch'): consumer.provision(self.root,self.raw)
        self.assertFalse((self.root/consumer.DONE).exists())
        self.assertFalse((self.root/consumer.JOURNAL).exists())
        self.assertIn('sonic:!:',(self.root/'etc/shadow').read_text())

    def test_expanded_public_manifest_checks_every_file_above_original_budget(self):
        path = self.root/consumer.MANIFEST
        value = json.loads(path.read_bytes())
        while len(value['files']) < 300:
            name = 'usr/lib/steve-firstboot/synthetic-artifact-'+str(len(value['files']))
            artifact = self.root/name
            artifact.write_bytes(b'public synthetic artifact'); artifact.chmod(0o644)
            value['files'][name] = hashlib.sha256(artifact.read_bytes()).hexdigest()
        path.write_text(json.dumps(value))
        tree = consumer.Files(self.root)
        try:
            consumer.verify_installation(tree)
            artifact.write_bytes(b'tampered')
            with self.assertRaisesRegex(ValueError, 'artifact-mismatch'):
                consumer.verify_installation(tree)
        finally: tree.close()

    def test_manifest_still_refuses_over_budget_and_boolean_schema_before_provisioning(self):
        path = self.root/consumer.MANIFEST
        value = json.loads(path.read_bytes())
        value['schema'] = True; path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, 'invalid-installation-manifest'):
            consumer.provision(self.root, self.raw)
        value['schema'] = 1
        for i in range(consumer.MAX_INSTALLATION_FILES+1):
            value['files']['usr/lib/steve-firstboot/unread-'+str(i)] = '0'*64
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, 'incomplete-installation-manifest'):
            consumer.provision(self.root, self.raw)
        self.assertFalse((self.root/consumer.JOURNAL).exists())
        self.assertFalse((self.root/consumer.DONE).exists())

    def test_inherited_host_key_and_invalid_completion_refused(self):
        path=self.root/'etc/ssh/ssh_host_ed25519_key'; path.write_text('inherited')
        with self.assertRaisesRegex(ValueError,'inherited-host-identity'): consumer.provision(self.root,self.raw)
        self.assertFalse((self.root/consumer.DONE).exists())
        done=self.root/consumer.DONE; done.write_text('{}'); done.chmod(0o600)
        with self.assertRaisesRegex(ValueError,'completion-marker'): consumer.provision(self.root,self.raw)

    def test_kernel_hostname_uses_only_validated_root_persisted_name(self):
        from unittest.mock import Mock
        path=self.root/'etc/hostname';path.write_text('family-frame\n');path.chmod(0o644)
        setter=Mock();consumer.apply_system_hostname(self.root,setter)
        setter.assert_called_once_with(b'family-frame')
        for text in ('frame.local\n','-frame\n','frame\nother\n'):
            path.write_text(text);setter.reset_mock()
            with self.assertRaises(ValueError):consumer.apply_system_hostname(self.root,setter)
            setter.assert_not_called()

    def test_public_boot_flag_is_separate_from_private_journal_and_requires_completion(self):
        with self.assertRaises(ValueError):consumer.publish_boot_readiness(self.root)
        self.assertFalse((self.root/consumer.READY).exists())
        consumer.provision(self.root,self.raw)
        consumer.publish_boot_readiness(self.root)
        flag=self.root/consumer.READY
        self.assertEqual(flag.read_bytes(),consumer.READY_BYTES)
        self.assertEqual((flag.stat().st_uid,flag.stat().st_mode&0o777),(0,0o644))
        self.assertEqual((self.root/'var/lib/steve-firstboot').stat().st_mode&0o777,0o700)


if __name__ == '__main__': unittest.main()
