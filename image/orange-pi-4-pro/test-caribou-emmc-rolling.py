"""Offline tests for rolling backup retention with simulated device observations."""
from contextlib import closing, ExitStack
from pathlib import Path
import hashlib, os, runpy, sqlite3, stat, tempfile, types, unittest, sys, shutil
from unittest.mock import patch, Mock
from types import SimpleNamespace as NS
repo=Path(__file__).resolve().parents[2]
source=repo/'admin/steve-backup.py'
program=runpy.run_path(str(source))
globals_=program["create"].__globals__
backup_panel=types.ModuleType("csmp.backup_panel")
backup_panel.status=lambda **k:{}
sys.modules['csmp.backup_panel']=backup_panel
ctx={'__package__':'csmp','__name__':'csmp.backup_status'}
exec(compile((repo/'steve5150/backup_status.py').read_bytes(),'backup_status.py','exec'),ctx)
ctx['unit_properties']=lambda service,fields:{'ActiveState':'active' if service.endswith('.timer') else 'inactive','Result':'success','NextElapseUSecRealtime':'Tue 2027-01-12 01:00:00 UTC'}
def copy_to_stage(stage):
    paths=stage/'caribou-restore'
    paths.mkdir()
    shutil.copyfile(repo/'backup-management/bundle.py',paths/'bundle.py')
def simulated_kernel(stack):
    stack.enter_context(patch.object(os,"getuid",lambda:0,create=True))
    stack.enter_context(patch.object(os,"major",lambda dev:179,create=True))
    stack.enter_context(patch.object(os,"minor",lambda dev:dev%100,create=True))
class Tests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.root=Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.dest=self.root/'backups'
        self.dest.mkdir()
        self.db=self.root/'db'
        self.image=self.root/'a.jpg'
        self.image.write_bytes(b'photo')
        self.inputs={'photos/a.jpg':self.image}
        with closing(sqlite3.connect(self.db)) as conn:
            for t in ('sessions','auth_flows','pairing'):
                conn.execute('CREATE TABLE '+t+'(id TEXT)')
                conn.execute('INSERT INTO '+t+' VALUES (?)',('not retained',))
            conn.commit()
        copy_to_stage(self.root)
        simulated_kernel(self.stack)
    def setup_rolling(self):
        self.stack.enter_context(patch.dict(globals_,{"__file__":str(self.root/'backup.py'),"require_emmc":lambda *a:None}))
        for flag in ("O_NOFOLLOW","O_NONBLOCK","O_DIRECTORY"):
            self.stack.enter_context(patch.object(os,flag,0,create=True))
        # Windows has no directory-fsync API or Unix file permissions.
        old_open=os.open
        d=self.dest
        def sandbox_open(path,flags,*args,**kw):
            return old_open(d/'directory-fsync.test',os.O_CREAT|os.O_WRONLY) if Path(path)==d else old_open(path,flags,*args,**kw)
        self.stack.enter_context(patch.object(os,"open",sandbox_open))
        old_lstat=Path.lstat
        def lstat(path):
            actual=old_lstat(path)
            if path.suffix=='.tar' and path.parent==d:
                return NS(st_mode=stat.S_IFREG|0o600,st_uid=0,st_nlink=actual.st_nlink)
            return actual
        self.stack.enter_context(patch.object(Path,'lstat',lstat))
    def make(self,device="179:4"):
        return program['create'](destination=self.dest,source_files=lambda:self.inputs,
                                database=self.db,emmc_device_id=device)
    def test_missing_destination_refused_before_mkdir(self):
        missing=self.dest/'absent'
        with self.assertRaises(FileNotFoundError):
            program['create'](destination=missing,source_files=lambda:self.inputs,
                              database=self.db,emmc_device_id='179:4')
        self.assertFalse(missing.exists())
    def test_kernel_mount(self):
        dest=Mock()
        dest.resolve.return_value=dest
        dest.lstat.return_value=NS(st_mode=stat.S_IFDIR|0o700,st_uid=0,st_dev=4)
        dest.parent.stat.return_value.st_dev=2
        dest=unittest.mock.MagicMock(wraps=dest)
        dest.resolve.return_value=dest
        dest.__str__.return_value='/var/lib/steveos-ssmp/backups'
        dest.lstat.return_value=NS(st_mode=stat.S_IFDIR|0o700,st_uid=0,st_dev=4)
        dest.parent.stat.return_value.st_dev=2
        fs=Mock()
        fs.stat.return_value.st_dev=11
        self.stack.enter_context(patch.dict(globals_,{'Path':lambda p:fs}))
        valid='52 19 179:4 /Caribou/backups /var/lib/steveos-ssmp/backups rw,nodev,nosuid,noexec - ext4 /dev/mmcblk0p4 rw'
        for mount in ('',valid.replace("rw,","ro,"),valid.replace('ext4','vfat'),valid.replace('179:4','179:2'),valid.replace('/var/lib','/other')):
            fs.read_text.return_value=mount
            with self.assertRaises(ValueError):
                program['require_emmc'](dest,'179:4')
        fs.read_text.return_value=valid
        program['require_emmc'](dest,'179:4')
        for serial in ('179:2','','wrong'):
            with self.assertRaises(ValueError):
                program['require_emmc'](dest,serial)
        for dev in (2,4):
            fs.stat.return_value.st_dev=dev
            with self.assertRaises(ValueError):
                program['require_emmc'](dest,'179:4')
    def test_rotate_and_readback(self):
        self.setup_rolling()
        other=self.dest/'notes.tar'
        other.write_bytes(b'not a backup')
        latest=[self.make() for i in range(4)]
        self.assertEqual(program['snapshots'](self.dest),latest[-2:])
        for p in latest[-2:]:
            self.assertEqual(program['verify'](p)['files'],2)
        self.assertEqual(other.read_bytes(),b'not a backup')
    def test_bad_new_archive_preserves_both(self):
        self.setup_rolling()
        pair=[self.make(),self.make()]
        with patch.dict(globals_,{'verify':Mock(side_effect=ValueError('verification failed'))}):
            with self.assertRaisesRegex(ValueError,'verification failed'):
                self.make()
        self.assertEqual(program['snapshots'](self.dest),pair)
    def test_bad_restore_syntax_preserves_both(self):
        self.setup_rolling()
        pair=[self.make(),self.make()]
        self.inputs={'photos/Pictures/a.jpg':self.image}
        with self.assertRaisesRegex(ValueError,'unexpected backup member'):
            self.make()
        self.inputs={'settings/display_schedule.json':self.image}
        with self.assertRaises(ValueError):
            self.make()
        self.assertEqual(program['snapshots'](self.dest),pair)
    def test_wrong_mount_at_publish_preserves_previous(self):
        self.setup_rolling()
        pair=[self.make(),self.make()]
        with patch.dict(globals_,{'require_emmc':Mock(side_effect=[None,ValueError('wrong mount')])}):
            with self.assertRaisesRegex(ValueError,'wrong mount'):
                self.make()
        self.assertEqual(program['snapshots'](self.dest),pair)
    def test_rollback_clock_cannot_remove_or_displace(self):
        self.setup_rolling()
        pair=[self.make(),self.make()]
        newest=self.dest/'steve-20990101T000000-000000Z.tar'
        pair[1].rename(newest)
        with self.assertRaisesRegex(ValueError,'clock'):
            self.make()
        self.assertEqual(program['snapshots'](self.dest),[pair[0],newest])
    def test_corrupt_prior_preserved(self):
        self.setup_rolling()
        pair=[self.make(),self.make()]
        pair[1].write_bytes(b'corrupt')
        with self.assertRaises(Exception):
            self.make()
        self.assertTrue(all(p.is_file() for p in pair))
        self.assertEqual(len(program['snapshots'](self.dest)),3)
    def test_no_space_preserves_previous(self):
        self.setup_rolling()
        pair=[self.make(),self.make()]
        with patch.object(shutil,'disk_usage',lambda path:NS(free=0)):
            with self.assertRaisesRegex(ValueError,'insufficient backup space'):
                self.make()
        self.assertEqual(program['snapshots'](self.dest),pair)
    def test_status(self):
        self.setup_rolling()
        self.make()
        self.make()
        old=Path.stat
        d=self.dest
        def statmount(p,*args,**kw):
            if p==d and not args and not kw:
                return NS(st_dev=4)
            return old(p,*args,**kw)
        with patch.dict('os.environ',{'CARIBOU_EMMC_BACKUP_DEVICE_ID':'179:4'}),patch.object(Path,'stat',statmount):
            status=ctx['backup_status'](self.dest)
            self.assertEqual(status['retainedLimit'],2)
            self.assertEqual(status['count'],2)
            self.assertTrue(status['available'])
        with patch.dict('os.environ',{'CARIBOU_EMMC_BACKUP_DEVICE_ID':'179:4'}):
            status=ctx['backup_status'](self.dest)
            self.assertFalse(status['available'])
            self.assertEqual(status['count'],0)
    def test_other_targets_keep_seven(self):
        many=[self.make(None) for _ in range(8)]
        self.assertEqual(program['snapshots'](self.dest),many[-7:])
        self.assertEqual(ctx['backup_status'](self.dest)['retainedLimit'],7)
if __name__=='__main__':unittest.main(verbosity=2)
