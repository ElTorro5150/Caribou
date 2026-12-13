import hashlib,os,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import headless_probe as probe

class ProcessEvidenceTests(unittest.TestCase):
    def test_launcher_queries_real_flag_and_refuses_unset_or_error(self):
        for value in (0,-1):
            with patch.object(probe.ctypes,'CDLL',return_value=SimpleNamespace(prctl=lambda *args:value)):
                with self.assertRaisesRegex(ValueError,'launcher-no-new-privileges-required'):
                    probe.require_no_new_privileges()
        with patch.object(probe.ctypes,'CDLL',return_value=SimpleNamespace(prctl=lambda *args:1)):
            self.assertTrue(probe.require_no_new_privileges())

    def test_legacy_missing_status_field_requires_verified_launcher_and_ancestry(self):
        ui={'mnt':'mnt:1','pid':'pid:1'};web={'mnt':'mnt:2','pid':'pid:2'}
        for launcher,descendant in [(False,True),(True,False),(False,False)]:
            evidence=probe.web_process_evidence({'Seccomp':'2'},web,ui,descendant,launcher)
            self.assertFalse(evidence['webProcessNoNewPrivileges'])
        self.assertTrue(all(probe.web_process_evidence({'Seccomp':'2'},web,ui,True,True).values()))

    def test_explicit_unset_flag_or_missing_filter_or_shared_namespace_refused(self):
        ui={'mnt':'mnt:1','pid':'pid:1'};web={'mnt':'mnt:2','pid':'pid:2'}
        for fields,namespaces in [({'Seccomp':'2','NoNewPrivs':'0'},web),({'Seccomp':'0'},web),
                                  ({'Seccomp':'2'},dict(web,mnt=ui['mnt'])),({'Seccomp':'2'},dict(web,pid=ui['pid']))]:
            self.assertFalse(all(probe.web_process_evidence(fields,namespaces,ui,True,True).values()))

    def test_ancestry_is_bounded_fails_closed_and_rejects_unrelated_process(self):
        def reader(mapping):return lambda pid:'PPid:\t'+str(mapping[pid])+'\n'
        self.assertTrue(probe.descendant_of(30,10,reader({30:20,20:10})))
        self.assertFalse(probe.descendant_of(30,10,reader({30:20,20:1})))
        self.assertFalse(probe.descendant_of(30,10,reader({30:20,20:30})))
        self.assertFalse(probe.descendant_of(30,10,lambda pid:(_ for _ in ()).throw(PermissionError())))

    def test_unset_launcher_flag_refused_before_code_account_or_display(self):
        with patch.object(probe.os,'geteuid',return_value=0),patch.object(probe,'require_no_new_privileges',side_effect=ValueError('launcher-no-new-privileges-required')),patch.object(probe,'check_code') as code,patch.object(probe,'account') as account:
            with self.assertRaisesRegex(ValueError,'launcher-no-new-privileges-required'):probe.probe()
            code.assert_not_called();account.assert_not_called()

class AccountTests(unittest.TestCase):
    def user(self,**changes):
        values=dict(pw_name='steve-portal',pw_uid=995,pw_gid=995,pw_dir='/nonexistent',pw_shell='/usr/sbin/nologin');values.update(changes);return SimpleNamespace(**values)
    def context(self,user=None,groups=None,locked=True):
        from contextlib import ExitStack
        stack=ExitStack();user=user or self.user()
        stack.enter_context(patch.object(probe.pwd,'getpwnam',return_value=user))
        stack.enter_context(patch.object(probe.grp,'getgrgid',return_value=SimpleNamespace(gr_name='steve-portal')))
        stack.enter_context(patch.object(probe.os,'getgrouplist',return_value=groups or [995]))
        stack.enter_context(patch.object(probe.subprocess,'check_output',return_value='steve-portal '+('L' if locked else 'P')+' PUBLIC STATUS'))
        return stack
    def test_locked_nologin_account_without_extra_groups(self):
        with self.context():self.assertEqual(probe.account().pw_uid,995)
    def test_owner_root_interactive_or_home_account_refused(self):
        for user in [self.user(pw_uid=0),self.user(pw_uid=1000),self.user(pw_gid=0),self.user(pw_shell='/bin/bash'),self.user(pw_dir='/home/sonic')]:
            with self.context(user),self.assertRaises(ValueError):probe.account()
    def test_extra_authority_and_unlocked_login_refused(self):
        with self.context(groups=[995,27]),self.assertRaises(ValueError):probe.account()
        with self.context(locked=False),self.assertRaises(ValueError):probe.account()
    def test_absent_account_created_with_fixed_nologin_flags(self):
        user=self.user()
        with self.context(),patch.object(probe.pwd,'getpwnam',side_effect=[KeyError,user]),patch.object(probe.subprocess,'run') as run:
            self.assertEqual(probe.account().pw_uid,995)
            args=run.call_args.args[0]
            self.assertEqual(args,['/usr/sbin/useradd','--system','--user-group','--no-create-home','--home-dir','/nonexistent','--shell','/usr/sbin/nologin','steve-portal'])

@unittest.skipUnless(hasattr(os,'getuid') and os.getuid()==0,'root public-code trust fixture')
class CodeTests(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack
        self.tmp=tempfile.TemporaryDirectory(dir='/run');self.addCleanup(self.tmp.cleanup);self.base=Path(self.tmp.name);self.code=self.base/'code';self.code.mkdir(mode=0o755)
        self.hashes={}
        for name in probe.FILES:
            value=('PUBLIC '+name).encode();path=self.code/name;path.write_bytes(value);path.chmod(0o644);self.hashes[name]=hashlib.sha256(value).hexdigest()
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(probe,'CODE',self.code));self.stack.enter_context(patch.object(probe,'CODE_HASHES',self.hashes))
        self.stack.enter_context(patch.object(probe,'require_no_new_privileges',return_value=True))
    def test_exact_public_inventory(self):probe.check_code()
    def test_changed_code_refused(self):
        (self.code/'renderer.py').write_bytes(b'CHANGED')
        with self.assertRaisesRegex(ValueError,'pin-mismatch'):probe.check_code()
    def test_unknown_file_or_symlink_refused(self):
        extra=self.code/'extra';extra.write_bytes(b'PUBLIC')
        with self.assertRaisesRegex(ValueError,'unexpected-probe-file'):probe.check_code()
        extra.unlink();path=self.code/'renderer.py';path.unlink();path.symlink_to('/etc/shadow')
        with self.assertRaisesRegex(ValueError,'trusted-public-code'):probe.check_code()
    def test_writable_code_refused(self):
        (self.code/'renderer.py').chmod(0o666)
        with self.assertRaisesRegex(ValueError,'trusted-public-code'):probe.check_code()
    def test_public_certificates_readable_under_private_installer_umask(self):
        fixture=self.base/'tls';fixture.mkdir();old=os.umask(0o077)
        try:
            for name in ('leaf.crt','untrusted.crt','leaf.key','untrusted.key'):(fixture/name).write_bytes(b'PUBLIC SYNTHETIC FIXTURE')
        finally:os.umask(old)
        probe.fixture_permissions(fixture,SimpleNamespace(pw_uid=995,pw_gid=995))
        for name in ('leaf.crt','untrusted.crt'):self.assertEqual((fixture/name).stat().st_mode&0o777,0o644)
        for name in ('leaf.key','untrusted.key'):
            info=(fixture/name).stat();self.assertEqual(info.st_mode&0o777,0o400);self.assertEqual(info.st_uid,995)
    def test_existing_runtime_refused_without_account_or_display_changes(self):
        runtime=self.base/'runtime';runtime.mkdir()
        with patch.object(probe,'RUN',runtime),patch.object(probe,'account') as account,patch.object(probe.subprocess,'Popen') as start:
            with self.assertRaisesRegex(ValueError,'existing-probe-state'):probe.probe()
            account.assert_not_called();start.assert_not_called()
    def test_memory_reserve_refused_before_account_or_display_changes(self):
        original=Path.read_text
        def read(path,*args,**kwargs):return 'MemAvailable: 1024 kB\n' if str(path)=='/proc/meminfo' else original(path,*args,**kwargs)
        with patch.object(probe,'RUN',self.base/'new-run'),patch.object(probe,'STATUS',self.base/'new-status'),patch.object(Path,'read_text',read),patch.object(probe,'account') as account,patch.object(probe.subprocess,'Popen') as start:
            with self.assertRaisesRegex(ValueError,'memory-reserve'):probe.probe()
            account.assert_not_called();start.assert_not_called()

if __name__=='__main__':unittest.main()
