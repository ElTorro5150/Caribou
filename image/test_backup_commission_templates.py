"""Fresh images carry inert commissioning templates, never owner's mount units."""
import unittest
from pathlib import Path
import current_features

class BackupTemplateTests(unittest.TestCase):
    def test_fresh_backup_templates_are_v2_and_never_auto_enroll_storage(self):
        mapping=current_features.inventory();source=Path(__file__).parents[1]
        self.assertEqual(mapping['usr/share/steve-backup-setup/install-template.py'],'admin/backup-external/commission-v2-template.py')
        self.assertEqual(mapping['usr/share/steve-backup-setup/first-backup-template.py'],'admin/backup-external/first-v2-template.py')
        for name in ('mnt-frameos.mount','srv-frameos-steve5150-backups.mount','steve-backup.service','steve-backup-helpers.service','steve-backup.timer'):
            self.assertIn('usr/share/steve-backup-setup/'+name,mapping)
            self.assertNotIn('etc/systemd/system/'+name,mapping)
        volume=(source/mapping['usr/share/steve-backup-setup/mnt-frameos.mount']).read_bytes()
        self.assertEqual(volume.count(b'@STORAGE_UUID@'),2)
        destination=(source/mapping['usr/share/steve-backup-setup/srv-frameos-steve5150-backups.mount']).read_bytes()
        self.assertIn(b'.steve-current-backups-v2/snapshots',destination)
        self.assertNotIn(b'.steve-current-backups-v1',destination)

if __name__=='__main__':unittest.main()
