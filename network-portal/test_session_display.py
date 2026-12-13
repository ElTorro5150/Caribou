import json,os,socket,sys,tempfile,unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'network-pilot'))
import session_display as display
from physical_guard import atomic
BOOT='11111111-2222-3333-4444-555555555555'
@unittest.skipUnless(os.name=='posix' and os.geteuid()==0,'root native display regular/Unix-file fixtures')
class DisplayClaimTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir='/root');self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.base=self.root/'session';self.base.mkdir(mode=0o700)
        self.boot=self.root/'boot';self.boot.write_text(BOOT)
        self.status=self.root/'display.json';atomic(self.status,{'applied':True,'error':None,'screenAwake':True,'touchWakeContext':'a'*64,'bootId':BOOT},0o644)
        self.calls=[];self.frame=True;self.fail_schedule=False;self.stack=ExitStack();self.addCleanup(self.stack.close)
        for name,value in [('BASE',self.base),('CURRENT',self.base/'current.json'),('GUARD',self.root/'guard'),('AUTHORITY',self.root/'authority'),('DISPLAY_STATUS',self.status),('BOOT',self.boot)]:
            self.stack.enter_context(patch.object(display,name,value))
        self.stack.enter_context(patch.object(display,'service',side_effect=self.service))
        self.stack.enter_context(patch.object(display,'vt_current',return_value=1))
        self.stack.enter_context(patch.object(display,'vt_restore',side_effect=lambda value:self.calls.append(('vt',value))))
        self.stack.enter_context(patch.object(display,'quiesce_roles',side_effect=lambda *args:self.calls.append(('roles-quiet',))))
        self.stack.enter_context(patch.object(display,'current_xorgs',return_value=False))
        self.claim=object.__new__(display.DisplayClaim);self.claim.value=None
    def service(self,*args):
        self.calls.append(args)
        if args[:2]==('is-active','frameos.service'):return 'active' if self.frame else 'inactive'
        if args[:2]==('show','frameos.service'):return 'active' if self.frame else 'inactive'
        if args==('stop','frameos.service'):
            self.assertTrue(display.GUARD.exists() and display.AUTHORITY.exists())
            self.assertEqual(display.read_current()['phase'],'stopping');self.frame=False;return ''
        if args==('start','frameos.service'):
            self.assertFalse(display.GUARD.exists() or display.AUTHORITY.exists());self.frame=True;return ''
        if args==('restart','steve-display-schedule.service'):
            if self.fail_schedule:self.fail_schedule=False;raise RuntimeError('synthetic schedule retry')
            return ''
        raise AssertionError(args)
    def test_claim_is_durable_before_stop_and_recovery_restores(self):
        self.claim.begin();self.assertFalse(self.frame);self.assertTrue(self.claim.held())
        result=display.recover()
        self.assertTrue(result['slideshowRecovered']);self.assertTrue(self.frame);self.assertEqual(display.read_current()['phase'],'cleaned')
        self.assertFalse(display.GUARD.exists() or display.AUTHORITY.exists())
    def test_partial_claim_without_authority_never_restarts_a_display(self):
        self.claim.begin();value=display.read_current();value.update(phase='prepared',takeover=False)
        atomic(display.CURRENT,value);display.AUTHORITY.unlink();self.frame=True;self.calls=[]
        result=display.recover()
        self.assertFalse(result['slideshowRecovered']);self.assertEqual(self.calls,[('roles-quiet',)])
        self.assertFalse(display.GUARD.exists())
    def test_crash_before_guard_publication_leaves_no_unknown_global_claim(self):
        with patch.object(display,'publish_claim',side_effect=RuntimeError('synthetic pre-publication crash')):
            with self.assertRaises(RuntimeError):self.claim.begin()
        value=display.read_current();self.assertIsNotNone(value['guard'])
        self.assertFalse(display.GUARD.exists());self.assertTrue(self.frame)
        self.assertFalse(display.recover()['slideshowRecovered']);self.assertTrue(self.frame)
    def test_concurrent_empty_guard_is_never_replaced(self):
        original=display.publish_claim
        def race(source,target):
            if target==display.GUARD:display.GUARD.mkdir(mode=0o700)
            return original(source,target)
        with patch.object(display,'publish_claim',side_effect=race):
            with self.assertRaises(OSError):self.claim.begin()
        info=display.GUARD.stat();self.assertNotEqual([info.st_dev,info.st_ino],display.read_current()['guard'])
        with self.assertRaises(ValueError):display.recover()
        self.assertTrue(self.frame);self.assertFalse(display.AUTHORITY.exists())
    def test_unclaimed_preparation_never_removes_other_authority(self):
        self.claim.begin();value=display.read_current();value.update(phase='prepared',takeover=False,guard=None);atomic(display.CURRENT,value)
        self.calls=[];before=display.AUTHORITY.read_bytes();result=display.recover()
        self.assertFalse(result['recoveryNeeded']);self.assertEqual(self.calls,[]);self.assertEqual(display.AUTHORITY.read_bytes(),before)
    def test_changed_authority_is_not_removed_or_overridden(self):
        self.claim.begin();atomic(display.AUTHORITY,{'context':'b'*64,'bootId':BOOT});self.calls=[]
        with self.assertRaises(ValueError):display.recover()
        self.assertEqual(self.calls,[]);self.assertTrue(display.GUARD.exists());self.assertFalse(self.frame)
    def test_failed_schedule_after_release_can_be_retried(self):
        self.claim.begin();self.fail_schedule=True
        with self.assertRaises(RuntimeError):display.recover()
        self.assertEqual(display.read_current()['phase'],'released');self.assertTrue(self.frame)
        display.recover();self.assertEqual(display.read_current()['phase'],'cleaned');self.assertTrue(self.frame)
    def test_releasing_journal_recovers_after_one_claim_file_was_removed(self):
        self.claim.begin();value=display.read_current();value['phase']='releasing';atomic(display.CURRENT,value);display.AUTHORITY.unlink()
        display.recover();self.assertTrue(self.frame);self.assertEqual(display.read_current()['phase'],'cleaned')
    def test_network_recovery_failure_does_not_block_slideshow(self):
        self.claim.begin();value=display.read_current();value['pending']={};atomic(display.CURRENT,value)
        def unavailable():raise RuntimeError('synthetic manager unavailable')
        result=display.recover(unavailable)
        self.assertFalse(result['pendingRollbackConfirmed']);self.assertTrue(result['slideshowRecovered']);self.assertTrue(self.frame)
    def test_foreign_page_runtime_is_not_deleted_and_cannot_block_photos_after_process_cleanup(self):
        self.claim.begin();value=display.read_current();value['page']={'path':'/run/steve-portal-page-'+'a'*32,'inode':[1,2]};atomic(display.CURRENT,value)
        def foreign(*args):raise ValueError('synthetic foreign inode')
        with patch.dict(sys.modules,{'page_session':SimpleNamespace(remove_secrets=foreign)}):
            result=display.recover()
        self.assertFalse(result['pageSecretsRemoved']);self.assertTrue(result['slideshowRecovered']);self.assertTrue(self.frame)
    def test_photos_are_restored_before_attempting_potentially_slow_network_cleanup(self):
        self.claim.begin();value=display.read_current();value['pending']={};atomic(display.CURRENT,value)
        def slow_or_missing():
            self.assertTrue(self.frame)
            self.assertIn(('restart','steve-display-schedule.service'),self.calls)
            raise RuntimeError('synthetic network operation unavailable')
        result=display.recover(slow_or_missing)
        self.assertTrue(result['slideshowRecovered'])
    def test_manual_screen_off_ends_the_display_hold(self):
        self.claim.begin();value=json.loads(self.status.read_text());value['screenAwake']=False;atomic(self.status,value,0o644)
        self.assertFalse(self.claim.held())
    def test_released_record_will_not_start_frameos_over_a_new_owner(self):
        self.claim.begin();self.fail_schedule=True
        with self.assertRaises(RuntimeError):display.recover()
        display.GUARD.mkdir(mode=0o700);self.calls=[]
        with self.assertRaises(ValueError):display.recover()
        self.assertEqual(self.calls,[])

class StopUiTests(unittest.TestCase):
    def test_not_found_or_inactive_unit_is_safe_but_active_unit_blocks_handoff(self):
        for state,safe in [('LoadState=not-found\nActiveState=inactive\n',True),('LoadState=loaded\nActiveState=inactive\n',True),('LoadState=loaded\nActiveState=active\n',False)]:
            results=[SimpleNamespace(returncode=0),SimpleNamespace(returncode=0,stdout=state)]
            with patch.object(display.subprocess,'run',side_effect=results):
                if safe:display.stop_ui('steve-wifi-ui-'+'a'*16+'-1')
                else:
                    with self.assertRaises(ValueError):display.stop_ui('steve-wifi-ui-'+'a'*16+'-1')
    def test_foreign_unit_is_not_stopped(self):
        with patch.object(display.subprocess,'run') as run:
            with self.assertRaises(ValueError):display.stop_ui('frameos.service')
            run.assert_not_called()

class UnitMembershipTests(unittest.TestCase):
    def test_exact_service_only(self):
        self.assertTrue(display.belongs('0::/system.slice/steve-wifi-session.service\n'))
        self.assertFalse(display.belongs('0::/system.slice/steve-wifi-session.service-other\n'))

if __name__=='__main__':unittest.main()
