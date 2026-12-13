import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from steve5150.backup_status import backup_status

class BackupStatusTests(unittest.TestCase):
    def test_touchscreen_summary_uses_new_timer_without_reading_archives(self):
        panel={'available':True,'enrolled':True,'state':'ready',
               'last':{'createdAt':'2026-10-09T22:00:00+00:00','photoCount':23}}
        now=dt.datetime(2026,10,9,23,tzinfo=dt.timezone.utc).timestamp()
        with patch('steve5150.backup_status.backup_panel_status',return_value=panel), \
             patch('steve5150.backup_status.unit_properties',return_value={'ActiveState':'active'}) as units, \
             patch.object(Path,'iterdir',side_effect=AssertionError('archive access forbidden')):
            result=backup_status('/never/read/owner/archive',now=now)
        self.assertIsNone(result['issue']);self.assertIsNone(result['count'])
        self.assertEqual(units.call_args.args[0],'steve-touch-backup.timer')
        self.assertNotIn('photoCount',result)

    def test_touchscreen_error_and_running_states_are_honest(self):
        panel={'available':True,'enrolled':True,'state':'error','last':None}
        with patch('steve5150.backup_status.backup_panel_status',return_value=panel), \
             patch('steve5150.backup_status.unit_properties',return_value={'ActiveState':'active'}):
            self.assertEqual(backup_status('/unused')['issue'],'Backup drive needs attention')
            panel['state']='working'
            result=backup_status('/unused')
            self.assertTrue(result['running']);self.assertIsNone(result['issue'])

    def check(self, directory, timer=None, service=None):
        with patch("steve5150.backup_status.unit_properties",side_effect=[timer if timer is not None else {"ActiveState":"active","NextElapseUSecRealtime":"Sat 2026-10-10 08:19:48 UTC","LastTriggerUSec":""},service if service is not None else {"ActiveState":"inactive","Result":"success"}]):
            return backup_status(directory,now=dt.datetime(2026,10,9,23,tzinfo=dt.timezone.utc).timestamp())
    def test_private_summary_never_exposes_archive_path_or_contents(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"steve-20261009T220716-684301Z.tar";path.write_bytes(b"private");path.chmod(0o600)
            (Path(td)/"secret.txt").write_text("credential")
            result=self.check(td)
            self.assertEqual(result["count"],1)
            self.assertEqual(result["bytes"],7)
            self.assertIsNone(result["issue"])
            self.assertIsNone(result["lastScheduledAt"])
            self.assertIsNotNone(result["nextRunAt"])
            self.assertNotIn(td,str(result));self.assertNotIn("credential",str(result))
    def test_disabled_failed_stale_and_missing_backups_are_visible(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(self.check(td)["issue"],"No backup bundle found")
            self.assertEqual(self.check(td,timer={"ActiveState":"inactive"})["issue"],"Nightly backups are off")
            self.assertEqual(self.check(td,service={"Result":"exit-code","ActiveState":"failed"})["issue"],"Last backup attempt failed")
            path=Path(td)/"steve-20261001T220716-684301Z.tar";path.write_bytes(b"private");path.chmod(0o600)
            self.assertIn("36 hours",self.check(td)["issue"])
    def test_unavailable_status_and_unsafe_names_do_not_claim_success(self):
        with tempfile.TemporaryDirectory() as td:
            for name in ["steve-20269999T220716-684301Z.tar","steve-20261011T220716-684301Z.tar"]:
                (Path(td)/name).write_bytes(b"private");(Path(td)/name).chmod(0o600)
            self.assertEqual(self.check(td)["count"],0)
            with patch("steve5150.backup_status.unit_properties",return_value=None):
                result=backup_status(td)
            self.assertFalse(result["available"])
            self.assertEqual(result["issue"],"Backup status unavailable")
