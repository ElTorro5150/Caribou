import json
import os
from pathlib import Path
import tempfile
import unittest
from steve5150.backup_panel import status


@unittest.skipUnless(hasattr(os,'getuid'),'Linux summary ownership')
class BackupPanelTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'.steve-control').mkdir()
        self.file=self.root/'.steve-control/backup-status.json'
        self.value={'schema':1,'state':'preview','message':'Restore preview','observedAt':100,
                    'enrolled':True,'last':None,'preview':{'createdAt':'2026-11-16T21:00:00+00:00','photoCount':23}}
    def write(self):self.file.write_text(json.dumps(self.value));self.file.chmod(0o644)
    def read(self,now=101):return status(self.root,'America/Chicago',owner=os.getuid(),now=now)
    def test_only_public_metadata_and_local_time_are_returned(self):
        self.write();result=self.read()
        self.assertTrue(result['available']);self.assertEqual(result['preview']['photoCount'],23)
        self.assertIn('03:00 PM',result['preview']['label'])
        self.assertNotIn('archive',json.dumps(result))
    def test_expired_preview_cannot_show_confirmation(self):
        self.write();result=self.read(221)
        self.assertEqual(result['state'],'ready');self.assertIsNone(result['preview'])
    def test_unknown_fields_wrong_owner_mode_and_symlink_refused(self):
        self.value['privateArchive']='not-public';self.write();self.assertFalse(self.read()['available'])
        del self.value['privateArchive'];self.write();self.file.chmod(0o666);self.assertFalse(self.read()['available'])
        self.file.chmod(0o644)
        self.assertFalse(status(self.root,owner=os.getuid()+1,now=101)['available'])
        self.file.rename(self.root/'original');self.file.symlink_to(self.root/'original');self.assertFalse(self.read()['available'])
