import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from steve5150 import frame_status


class FrameStatusTests(unittest.TestCase):
    def test_missing_backup_unit_does_not_hide_healthy_services(self):
        from types import SimpleNamespace
        text='Id=frameos.service\nLoadState=loaded\nActiveState=active\n\nId=steve-backup.timer\nLoadState=not-found\nActiveState=inactive\n'
        with patch.object(frame_status.subprocess,'run',return_value=SimpleNamespace(stdout=text,returncode=1)):
            states=frame_status.service_states()
        self.assertEqual(states['frameos.service']['ActiveState'],'active')
        self.assertEqual(states['steve-backup.timer']['LoadState'],'not-found')

    def test_build_record_returns_only_pinned_revision_labels(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'BUILD.json'
            p.write_text(json.dumps({'applianceSourceCommit':'a'*40,
                'components':{'frameos':{'sourceCommit':'b'*40}},'private':'must-not-appear'}))
            self.assertEqual(frame_status.build_version(p),{'source':'a'*7,'runtime':'b'*7})
            p.write_text(json.dumps({'applianceSourceCommit':'<secret>','components':[]}))
            self.assertEqual(frame_status.build_version(p),{'source':None,'runtime':None})
            p.write_bytes(b'x'*65537)
            self.assertEqual(frame_status.build_version(p),{'source':None,'runtime':None})

    def test_photo_count_excludes_names_links_and_other_files(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'private-photo.jpg').write_bytes(b'not-read')
            (p/'.hidden.jpg').write_bytes(b'not-read');(p/'secret.txt').write_text('secret')
            (p/'folder.png').mkdir()
            self.assertEqual(frame_status.photo_summary(p),1)
            self.assertIsNone(frame_status.photo_summary(p/'missing'))

    def test_unconfigured_storage_is_explicit_and_does_not_scan_archives(self):
        with tempfile.TemporaryDirectory() as d, patch.object(frame_status,'service_states',return_value={}), \
            patch.object(frame_status,'network_addresses',return_value={'available':False,'addresses':[]}), \
            patch.object(frame_status,'backup_status') as backup, patch.object(frame_status,'build_version',return_value={}):
            result=frame_status.snapshot({'ASSETS_DIR':d,'DISPLAY_SCHEDULE_FILE':str(Path(d)/'missing'), 'BACKUP_DIR':'/never-read'})
            backup.assert_not_called()
            self.assertEqual(result['backups']['label'],'Not configured')
            self.assertEqual(result['slideshow'],'unavailable')
            self.assertEqual(result['photos'],0)
            self.assertNotIn('never-read',json.dumps(result))
