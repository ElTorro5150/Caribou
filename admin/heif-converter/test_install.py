import importlib.util,json,os,stat,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('heif_installer',Path(__file__).with_name('install.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

@unittest.skipUnless(os.name=='posix' and getattr(os,'geteuid',lambda:-1)()==0,'Root regular-file fixtures')
class InstallTransaction(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='heif-install-fixture-',dir='/root');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'srv/frameos').mkdir(parents=True)
        self.run=self.root/'operation';self.run.mkdir(mode=0o700)
        self.tx=m.Transaction(self.root,self.run)
        # File-transaction tests use public synthetic bytes; native codec
        # acceptance is separately exercised with signed ARM binaries.
        binary=b'public synthetic converter';copyright=b'public synthetic license'
        original=(m.BINARY_SHA,m.COPYRIGHT_SHA)
        self.addCleanup(lambda:setattr(m,'BINARY_SHA',original[0]))
        self.addCleanup(lambda:setattr(m,'COPYRIGHT_SHA',original[1]))
        m.BINARY_SHA=m.sha(binary);m.COPYRIGHT_SHA=m.sha(copyright)
        self.files={'heif-convert':(binary,0o755),'heif-convert.copyright':(copyright,0o644),
                    'heif-convert.origin.json':(m.ORIGIN_BYTES,0o644)}
    def test_success_is_readback_verified_and_recovery_is_noop(self):
        previous=os.umask(0o077)
        try:self.tx.install(self.files,lambda:None)
        finally:os.umask(previous)
        self.assertEqual(self.tx.dest.stat().st_mode&0o777,0o755)
        self.tx.recover()
        for name,(data,mode) in self.files.items():
            p=self.tx.dest/name;self.assertEqual(p.read_bytes(),data)
            self.assertEqual(p.stat().st_mode&0o777,mode);self.assertEqual(p.stat().st_nlink,1)
    def test_failed_generated_upload_removes_only_added_files(self):
        def fail():raise ValueError('synthetic-smoke-failure')
        with self.assertRaisesRegex(ValueError,'synthetic-smoke'):
            self.tx.install(self.files,fail)
        self.assertFalse(self.tx.dest.exists())
        self.tx.recover()
        self.assertEqual(json.loads(self.tx.journal.read_bytes())['phase'],'rolled-back')
    def test_existing_target_is_never_replaced(self):
        self.tx.dest.mkdir();p=self.tx.dest/'heif-convert';p.write_bytes(b'preserve')
        with self.assertRaisesRegex(ValueError,'existing-converter'):
            self.tx.install(self.files,lambda:None)
        self.assertEqual(p.read_bytes(),b'preserve')
    def test_symlink_directory_cannot_redirect_installation(self):
        other=self.root/'other';other.mkdir();self.tx.dest.symlink_to(other,target_is_directory=True)
        with self.assertRaises(ValueError):self.tx.install(self.files,lambda:None)
        self.assertFalse(list(other.iterdir()))
    def test_changed_file_is_retained_on_failed_smoke(self):
        def fail():
            (self.tx.dest/'heif-convert').write_bytes(b'changed by another root operation')
            raise RuntimeError('synthetic')
        with self.assertRaisesRegex(ValueError,'changed-added-file-retained'):
            self.tx.install(self.files,fail)
        self.assertEqual((self.tx.dest/'heif-convert').read_bytes(),b'changed by another root operation')
    def test_independent_recovery_after_crash_between_link_and_unlink(self):
        class Crash(BaseException):pass
        original_unlink=os.unlink
        def interrupted(path,*a,**kw):
            if Path(path).name.startswith('.steve-heif-'):raise Crash()
            return original_unlink(path,*a,**kw)
        with patch.object(self.tx,'recover',side_effect=Crash):
            with patch.object(os,'unlink',interrupted):
                with self.assertRaises(Crash):self.tx.install(self.files,lambda:None)
        m.Transaction(self.root,self.run).recover()
        self.assertFalse(self.tx.dest.exists())
    def test_existing_operation_cannot_be_replayed_as_new_install(self):
        self.tx.install(self.files,lambda:None)
        with self.assertRaisesRegex(ValueError,'existing-operation'):
            self.tx.install(self.files,lambda:None)
