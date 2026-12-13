import json,os,stat,tempfile,unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import physical_guard as guard

@unittest.skipUnless(os.name=='posix' and os.geteuid()==0,'root regular-file display recovery fixtures')
class DisplayRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir='/root');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.calls=[];self.stack=ExitStack();self.addCleanup(self.stack.close)
        for name,file in [('INPUT',self.root),('STATE',self.root/'state.json'),('GUARD',self.root/'guard'),('AUTHORITY',self.root/'authority.json')]:
            self.stack.enter_context(patch.object(guard,name,file))
        self.stack.enter_context(patch.object(guard,'vt_current',return_value=1))
        self.stack.enter_context(patch.object(guard,'vt_restore',side_effect=lambda number:self.calls.append(('restore-vt',number))))
        self.stack.enter_context(patch.object(guard,'quiesce_roles',side_effect=lambda:self.calls.append(('stop-isolated-roles',))))
        self.stack.enter_context(patch.object(guard,'run',side_effect=self.service_call))
        self.status={'applied':True,'error':None,'screenAwake':True,'touchWakeContext':'a'*64,'bootId':'public-synthetic-boot'}
    def service_call(self,*args):
        self.calls.append(args)
        return 'inactive' if '--value' in args else 'active'
    def test_claim_precedes_slideshow_stop_and_recovery_releases_before_restart(self):
        guard.prepare(self.status)
        self.assertEqual(json.loads(guard.root_file(guard.STATE,private=True))['phase'],'display-active')
        self.assertEqual(guard.AUTHORITY.stat().st_mode&0o777,0o600)
        self.assertEqual(guard.GUARD.stat().st_mode&0o777,0o700)
        self.assertEqual(guard.recover(),{'recoveryNeeded':True,'slideshowRecovered':True,'originalVTRestored':True})
        self.assertFalse(guard.AUTHORITY.exists());self.assertFalse(guard.GUARD.exists())
        stop=self.calls.index(('/usr/bin/systemctl','stop','frameos.service'))
        start=self.calls.index(('/usr/bin/systemctl','start','frameos.service'))
        self.assertLess(stop,start)
        self.assertLess(self.calls.index(('stop-isolated-roles',)),self.calls.index(('restore-vt',1)))
        self.assertEqual(guard.recover(),{'recoveryNeeded':False,'previousRecoveryCompleted':True})
        self.assertEqual(self.calls.count(('/usr/bin/systemctl','start','frameos.service')),1)
    def test_stop_error_leaves_durable_record_and_independent_recovery_works(self):
        def fail(*args):
            if args==('/usr/bin/systemctl','stop','frameos.service'):raise RuntimeError('synthetic stop failure')
            return self.service_call(*args)
        with patch.object(guard,'run',side_effect=fail),self.assertRaises(RuntimeError):guard.prepare(self.status)
        self.assertEqual(json.loads(guard.root_file(guard.STATE,private=True))['phase'],'stopping')
        self.assertTrue(guard.recover()['slideshowRecovered'])
    def test_vt_error_does_not_prevent_slideshow_recovery(self):
        guard.prepare(self.status)
        with patch.object(guard,'vt_restore',side_effect=OSError()):result=guard.recover()
        self.assertFalse(result['originalVTRestored']);self.assertTrue(result['slideshowRecovered'])
    def test_sleep_error_pending_apply_and_existing_owner_refused_without_stop(self):
        for changes in [{'screenAwake':False},{'screenAwake':None},{'applied':False},{'error':'synthetic'}]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):guard.prepare(dict(self.status,**changes))
            self.assertFalse(guard.STATE.exists())
        guard.GUARD.mkdir(mode=0o700)
        with self.assertRaises(ValueError):guard.prepare(self.status)
        self.assertNotIn(('/usr/bin/systemctl','stop','frameos.service'),self.calls)
    def test_foreign_authority_is_not_deleted_or_overwritten(self):
        guard.prepare(self.status);guard.atomic(guard.AUTHORITY,{'context':'b'*64,'bootId':'other'})
        with self.assertRaises(ValueError):guard.recover()
        self.assertTrue(guard.GUARD.exists());self.assertEqual(json.loads(guard.AUTHORITY.read_text())['bootId'],'other')
        self.assertNotIn(('restore-vt',1),self.calls)
        self.assertNotIn(('/usr/bin/systemctl','start','frameos.service'),self.calls)
    def test_prepare_race_does_not_touch_another_displays_identical_context(self):
        value=guard.ready(self.status);guard.atomic(guard.STATE,value)
        guard.GUARD.mkdir(mode=0o700);guard.atomic(guard.AUTHORITY,value['authority'])
        self.assertEqual(guard.recover(),{'recoveryNeeded':False,'displayTakeoverNeverStarted':True})
        self.assertTrue(guard.GUARD.exists());self.assertTrue(guard.AUTHORITY.exists())
        self.assertNotIn(('/usr/bin/systemctl','start','frameos.service'),self.calls)
    def test_private_journal_symlink_or_wrong_mode_refused(self):
        guard.prepare(self.status);guard.STATE.chmod(0o644)
        with self.assertRaises(ValueError):guard.recover()
        guard.STATE.unlink();guard.STATE.symlink_to(guard.AUTHORITY)
        with self.assertRaises(OSError):guard.recover()
    def test_missing_record_does_not_start_or_stop_any_service(self):
        self.assertEqual(guard.recover(),{'recoveryNeeded':False});self.assertEqual(self.calls,[])



class UnitMembershipTests(unittest.TestCase):
    def test_v1_and_unified_membership_including_trailing_newline(self):
        for value in ['0::/system.slice/steve-wifi-session.service\n','12:cpu:/system.slice/steve-wifi-session.service\n5:memory:/system.slice/steve-wifi-session.service\n']:
            self.assertTrue(guard.in_unit(value,'/steve-wifi-session.service'))
    def test_unit_prefix_or_suffix_cannot_impersonate_the_fixed_service(self):
        for value in ['0::/other-steve-wifi-session.service\n','0::/steve-wifi-session.service-other\n','0::/steve-wifi-session.service.evil\n']:
            self.assertFalse(guard.in_unit(value,'steve-wifi-session.service'))

if __name__=='__main__':unittest.main()
