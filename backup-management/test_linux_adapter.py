"""Actual root/ARM filesystem integration; all input is freshly synthetic."""
import base64
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from controller import Controller, UNITS, BACKUP_WRITERS
from identity_recovery import CA_BASE, SSH_PRIVATE, SSH_PUBLIC, DB_PATH
from linux_adapter import LinuxAdapter, directory
from steve5150.db import SCHEMA
import test_identity_admission as synthetic_identity
from test_restore_policy import row


@unittest.skipUnless(hasattr(os,'geteuid') and os.geteuid()==0,'isolated root filesystem fixture')
class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):synthetic_identity.AdmissionTests.setUpClass()
    @classmethod
    def tearDownClass(cls):synthetic_identity.AdmissionTests.tearDownClass()

    def setUp(self):
        parent=Path(os.environ.get('STEVE_BACKUP_TEST_ROOT','/run'))
        self.temp=tempfile.TemporaryDirectory(prefix='steve-backup-adapter-',dir=parent)
        self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.root.chmod(0o700)
        def folder(name,uid=0,mode=0o755):
            p=self.root/name;p.mkdir(parents=True,exist_ok=True);p.chmod(mode);os.chown(p,uid,uid);return p
        def file(name,data,uid=0,mode=0o600):
            p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(data);p.chmod(mode);os.chown(p,uid,uid)
        self.file=file
        folder('var/lib');folder('etc');folder('srv/assets',1000,0o700)
        folder('srv/assets/.steve-control',1000,0o700)
        folder('srv/frameos/state/steve5150/app',1000,0o700)
        folder('home/sonic/.ssh',1000,0o700)
        folder('external');folder('external/.steve-touch-backups-v1',0,0o700)
        folder('external/.steve-current-backups-v3/checkpoints',0,0o700)
        file('external/.steve-current-backups-v3/checkpoints/original',b'protected synthetic original')
        file('etc/hostname',b'synthetic\n',mode=0o644)
        for path,name in [(SSH_PRIVATE,'ssh-key'),(SSH_PUBLIC,'ssh-key.pub')]:
            file(path,(synthetic_identity.AdmissionTests.root/name).read_bytes(),mode=0o644 if path==SSH_PUBLIC else 0o600)
        for name in ('root.crt','root.key','intermediate.crt','intermediate.key'):
            file(CA_BASE+name,(synthetic_identity.AdmissionTests.root/name).read_bytes(),uid=1000)
        file('srv/frameos/steve5150/config.env',b'SYNTHETIC=true\n',uid=1000,mode=0o600)
        file('srv/frameos/state/frameos/frame.json',b'{"synthetic":true}',uid=1000)
        file('home/sonic/.ssh/authorized_keys',b'synthetic-public-key\n',uid=1000)
        file('srv/assets/synthetic.jpg',b'original synthetic picture',uid=1000)
        file('srv/frameos/state/steve5150/app/display_schedule.json',b'{"enabled":true,"timezone":"America/Chicago","wakeTime":"05:30","sleepTime":"19:30"}',uid=1000)
        source=Path(__file__).resolve().parents[1]/'steve5150/db.py'
        file('srv/frameos/steve5150/app/steve5150/db.py',source.read_bytes(),mode=0o644)
        self.database=self.root/DB_PATH
        with sqlite3.connect(self.database) as db:
            db.executescript(SCHEMA);self.insert(db,row(counter=5))
        self.database.chmod(0o600);os.chown(self.database,1000,1000)
        root=self.root
        class FixtureAdapter(LinuxAdapter):
            def __init__(self):
                super().__init__(root);self.active=list(UNITS);self.slide={'interval':30,'imageOrder':'alphabetical'}
                self.fail_apply=False;self.auth_after_commit=False;self.auth_failed_once=False
            def mounted(self):return directory(root/'external/.steve-touch-backups-v1')
            def admit_operation(self,action):
                return ([u for u in UNITS if u in self.active] if action=='restore' else [u for u in BACKUP_WRITERS if u in self.active]),dict(self.slide)
            def stop(self,units):self.active=[u for u in self.active if u not in units]
            def start(self,units):
                self.active=[u for u in UNITS if u in self.active or u in units]
                if self.auth_after_commit and 'steve5150-app.service' in units and not self.auth_failed_once:
                    self.auth_failed_once=True
                    with sqlite3.connect(root/DB_PATH) as db:db.execute('UPDATE credentials SET sign_count=101 WHERE credential_id=?',('device1',))
                    raise RuntimeError('synthetic service failure after authentication resumed')
            def apply_pending_slideshow(self):
                pending=self.record('pending-slideshow')
                if pending:self.slide=dict(pending);(self.state/'pending-slideshow.json').unlink()
            def boot_id(self):return 'synthetic-boot'
            def apply_restore(self,checkpoint):
                result=super().apply_restore(checkpoint)
                if self.fail_apply:self.fail_apply=False;raise RuntimeError('synthetic failure after file writes')
                return result
        self.adapter=FixtureAdapter();self.controller=Controller(self.adapter)

    @staticmethod
    def insert(db,item):
        item={**item,'public_key':base64.b64decode(item['public_key'])}
        db.execute('INSERT INTO credentials('+','.join(item)+') VALUES('+','.join('?' for _ in item)+')',tuple(item.values()))

    def test_real_backup_admission_reads_provisioned_frame_config(self):
        # Exercise production admission rather than the service-effect fixture's
        # override. Firstboot and SSMP use the private state directory; there is
        # deliberately no obsolete current/frame.json file in this fixture.
        frame = self.root/'srv/frameos/state/frameos/frame.json'
        self.file(frame.relative_to(self.root), b'{"frameAccessKey":"synthetic-admission-key"}', uid=1000)
        adapter = self.adapter
        self.assertEqual(adapter.frame, frame)
        self.assertFalse((self.root/'srv/frameos/current/frame.json').exists())
        from steve5150.frameos_control import _access_key
        def query(path):
            self.assertEqual(_access_key(path), 'synthetic-admission-key')
            return {'slideshowInterval': 300, 'imageOrder': 'random'}
        def state(unit):
            return 'active' if unit in UNITS[:3] else 'inactive'
        with patch.object(adapter, 'state_of', side_effect=state), patch('steve5150.frameos_control.get_frameos_status', side_effect=query):
            active, settings = LinuxAdapter.admit_operation(adapter, 'backup')
        self.assertEqual(active, list(UNITS[1:3]))
        self.assertEqual(settings, {'interval':300,'imageOrder':'random'})

    def test_snapshot_accepts_provisioned_private_env_owner(self):
        path = self.root/'srv/frameos/steve5150/config.env'
        self.assertEqual(path.stat().st_uid, 1000)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        sources = self.adapter.sources(self.adapter.slide)
        self.assertEqual(sources['recovery/config.env'], b'SYNTHETIC=true\n')
        self.assertEqual(self.adapter.active, list(UNITS))
        os.chown(path, 0, 0)
        with self.assertRaisesRegex(ValueError, 'private data file required'):
            self.adapter.sources(self.adapter.slide)

    def location_roundtrip(self,location):
        from dataclasses import asdict
        from steve5150.weather import WeatherSettings
        weather=asdict(WeatherSettings(enabled=True,location=location,locationQuery=location['label'].split()[-1],units='celsius',clockEnabled=True,clockFormat='24',combineWidgets=True,showSource=False))
        schedule={'enabled':True,'timezone':location['timezone'],'wakeTime':'06:15','sleepTime':'21:45'}
        self.file('srv/frameos/state/steve5150/app/weather_settings.json',json.dumps(weather).encode(),uid=1000)
        self.file('srv/frameos/state/steve5150/app/display_schedule.json',json.dumps(schedule).encode(),uid=1000)
        self.controller.perform('backup')
        self.file('srv/frameos/state/steve5150/app/weather_settings.json',json.dumps(asdict(WeatherSettings())).encode(),uid=1000)
        self.file('srv/frameos/state/steve5150/app/display_schedule.json',b'{"enabled":false,"timezone":"UTC","wakeTime":"07:00","sleepTime":"22:00"}',uid=1000)
        self.controller.perform('preview');self.controller.perform('restore')
        self.assertEqual(json.loads((self.adapter.app/'weather_settings.json').read_text()),weather)
        self.assertEqual(json.loads((self.adapter.app/'display_schedule.json').read_text()),schedule)

    def test_backup_restore_preserves_selected_90210_and_preferences(self):
        self.location_roundtrip({'id':12345,'label':'Synthetic 90210','latitude':34.0736,'longitude':-118.4004,'timezone':'America/Los_Angeles','country':'US'})

    def test_backup_restore_preserves_different_selected_location(self):
        self.location_roundtrip({'id':67890,'label':'Synthetic 72701','latitude':36.0626,'longitude':-94.1574,'timezone':'America/Chicago','country':'US'})

    def change_current_data(self):
        self.file('srv/assets/synthetic.jpg',b'new owner picture',uid=1000)
        self.file('srv/assets/new.jpg',b'newer extra picture',uid=1000)
        self.adapter.slide={'interval':900,'imageOrder':'random'}
        with sqlite3.connect(self.database) as db:
            db.execute('UPDATE credentials SET sign_count=99,revoked_at=70 WHERE credential_id=?',('device1',))
            self.insert(db,row('newdevice',counter=11))

    def test_backup_and_restore_real_files_keep_current_identity_and_revocations(self):
        keys=(self.root/SSH_PRIVATE).read_bytes(),(self.root/(CA_BASE+'root.key')).read_bytes()
        self.controller.perform('backup');self.change_current_data()
        self.controller.perform('preview');self.controller.perform('restore')
        self.assertEqual((self.root/'srv/assets/synthetic.jpg').read_bytes(),b'original synthetic picture')
        self.assertFalse((self.root/'srv/assets/new.jpg').exists())
        self.assertEqual(self.adapter.slide,{'interval':30,'imageOrder':'alphabetical'})
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute('SELECT sign_count,revoked_at FROM credentials WHERE credential_id=?',('device1',)).fetchone(),(99,70))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM credentials').fetchone()[0],2)
            for table in ('sessions','auth_flows','pairing'):self.assertEqual(db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)
        self.assertEqual(keys,((self.root/SSH_PRIVATE).read_bytes(),(self.root/(CA_BASE+'root.key')).read_bytes()))
        self.assertEqual((self.root/'external/.steve-current-backups-v3/checkpoints/original').read_bytes(),b'protected synthetic original')
        self.assertEqual(self.database.stat().st_uid,1000);self.assertEqual(self.database.stat().st_mode&0o777,0o600)

    def test_failed_restore_recovers_preimages_and_preferences(self):
        self.controller.perform('backup');self.change_current_data();self.controller.perform('preview')
        self.adapter.fail_apply=True
        with self.assertRaises(RuntimeError):self.controller.perform('restore')
        self.assertEqual((self.root/'srv/assets/synthetic.jpg').read_bytes(),b'new owner picture')
        self.assertTrue((self.root/'srv/assets/new.jpg').exists())
        self.assertEqual(self.adapter.slide,{'interval':900,'imageOrder':'random'})
        self.assertEqual(self.adapter.operation()['phase'],'recovered')

    def test_post_commit_restart_failure_never_rewinds_real_database_counter(self):
        self.controller.perform('backup');self.change_current_data();self.controller.perform('preview')
        self.adapter.auth_after_commit=True
        with self.assertRaises(RuntimeError):self.controller.perform('restore')
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute('SELECT sign_count FROM credentials WHERE credential_id=?',('device1',)).fetchone()[0],101)
        self.assertEqual(self.adapter.operation()['phase'],'complete')

    def test_reenrollment_independently_admits_existing_same_frame_archive(self):
        from commission import Backend
        self.controller.perform('backup')
        namespace = self.adapter.mounted()
        backend = Backend(self.root)
        with patch('commission.storage.admitted_mount', return_value=namespace):
            result = backend.existing_namespace(namespace, {'synthetic': True})
            self.assertEqual(result['photoCount'], 1)
        original_public = self.root/SSH_PUBLIC
        original_public.write_bytes(b'invalid replacement identity')
        with patch('commission.storage.admitted_mount', return_value=namespace), self.assertRaises(ValueError):
            backend.existing_namespace(namespace, {'synthetic': True})

    def test_unverified_empty_namespace_is_not_modified_during_reenrollment(self):
        from commission import Backend
        namespace = self.adapter.mounted()
        self.assertEqual(list(namespace.iterdir()), [])
        with patch('commission.storage.admitted_mount', return_value=namespace), self.assertRaises(ValueError):
            Backend(self.root).existing_namespace(namespace, {'synthetic': True})
        self.assertEqual(list(namespace.iterdir()), [])

@unittest.skipUnless(hasattr(os,'geteuid') and os.geteuid()==0,'isolated root control fixture')
class ControlDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='steve-control-test-', dir='/run')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root/'var/lib').mkdir(parents=True)
        assets = self.root/'srv/assets'
        assets.mkdir(parents=True, mode=0o700)
        assets.chmod(0o700); os.chown(assets,1000,1000)
        control = assets/'.steve-control'
        control.mkdir(mode=0o700); os.chown(control,1000,1000)
        self.adapter = LinuxAdapter(self.root)

    def test_first_boot_creates_only_private_sonic_control_directory(self):
        control = self.root/'srv/assets/.steve-control'
        control.rmdir()
        self.adapter.ensure_control()
        self.assertEqual(control.stat().st_uid, 1000)
        self.assertEqual(control.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.adapter.assets.stat().st_uid, 1000)
        self.assertEqual(self.adapter.assets.stat().st_mode & 0o777, 0o700)
        self.adapter.publish('ready', 'Synthetic status')
        self.assertEqual((control/'backup-status.json').stat().st_uid, 0)

    def test_first_boot_retry_adopts_only_empty_private_root_control(self):
        control = self.root/'srv/assets/.steve-control'
        control.rmdir(); control.mkdir(mode=0o700)
        (control/'unexpected').write_bytes(b'keep')
        with self.assertRaises(ValueError): self.adapter.ensure_control()
        self.assertEqual(control.stat().st_uid, 0)
        (control/'unexpected').unlink()
        self.adapter.ensure_control()
        self.assertEqual(control.stat().st_uid, 1000)

    def test_control_symlink_and_rename_race_cannot_redirect_root_status_writes(self):
        control = self.root/'srv/assets/.steve-control'
        outside = self.root/'outside'; outside.mkdir(mode=0o700)
        control.rmdir(); control.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError): self.adapter.publish('ready', 'Synthetic status')
        self.assertFalse((outside/'backup-status.json').exists())
        control.unlink(); control.mkdir(mode=0o700); os.chown(control,1000,1000)
        original = os.rename
        def rename(source, target, **kwargs):
            original(control, self.root/'retained-control')
            control.symlink_to(outside, target_is_directory=True)
            return original(source, target, **kwargs)
        with patch('linux_adapter.os.rename', side_effect=rename):
            self.adapter.publish('ready', 'Synthetic status')
        self.assertFalse((outside/'backup-status.json').exists())
        self.assertTrue((self.root/'retained-control/backup-status.json').exists())

    def test_metadata_request_is_literal_fresh_private_and_consumed_inside_held_directory(self):
        request = self.root/'srv/assets/.steve-control/backup-status-request'
        for data, age in ((b'backup\n',0), (b'status\n',40), (b'status\n',0)):
            request.write_bytes(data); request.chmod(0o600); os.chown(request,1000,1000)
            import time
            stamp = time.time()-age; os.utime(request,(stamp,stamp))
            if data == b'status\n' and age == 0:
                self.adapter.consume_status_request()
                self.assertFalse(request.exists())
            else:
                with self.assertRaises(ValueError): self.adapter.consume_status_request()
                self.assertTrue(request.exists()); request.unlink()


if __name__=='__main__':unittest.main()
