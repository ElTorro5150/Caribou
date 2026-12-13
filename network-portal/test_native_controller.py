import json,os,sys,tempfile,unittest
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'network-pilot'))
import native_controller as native
import handoff_state
from test_handoff_state import Manager,BOOT,CHECK,DEVICE,ACTIVE

@unittest.skipUnless(os.name=='posix' and os.geteuid()==0,'root native admission/handoff fixtures')
class NativeControllerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir='/root');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.directory=self.root/'ui';self.directory.mkdir(mode=0o700)
        self.boot=self.root/'boot';self.boot.write_text(BOOT)
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(native,'BOOT',self.boot));self.stack.enter_context(patch.object(handoff_state,'BOOT',self.boot))
        self.parent=self.stack.enter_context(patch.object(native,'parent_identity',return_value='123'))
        self.stack.enter_context(patch.object(handoff_state.time,'clock_gettime',return_value=100))
        self.manager=Manager();self.clock=lambda:50
        self.manager.values.update(ConnectivityCheckAvailable=True,ConnectivityCheckEnabled=True,ConnectivityCheckUri='http://network-test.debian.org/nm')
        self.value={'schema':1,'ready':True,'boot':BOOT,'parentPid':22,'parentStart':'123','resume':None}
    def create(self):
        path=self.directory/'admission.json'
        path.write_text(json.dumps(self.value));path.chmod(0o600)
        return native.NativeController(self.manager,self.directory,clock=self.clock)
    def active(self):
        controller=self.create();controller.attempt.checkpoint=CHECK;controller.attempt.device=DEVICE;controller.attempt.active=ACTIVE;controller.attempt.deadline=350
        controller.flow.state='needs-sign-in';return controller
    def test_signin_only_writes_metadata_and_requests_exit_without_keep(self):
        controller=self.active();controller.request_sign_in()
        self.assertTrue(controller.requested);self.assertEqual(controller.store.read()[0],'requested')
        self.assertEqual(self.manager.calls,[])
        self.assertNotIn('password',controller.store.path.read_text())
    def test_signin_before_detected_portal_is_refused_without_file(self):
        controller=self.create()
        with self.assertRaises(RuntimeError):controller.request_sign_in()
        self.assertFalse(controller.store.path.exists());self.assertEqual(self.manager.calls,[])
    def test_changed_parent_refuses_before_checkpoint_creation(self):
        controller=self.create();controller.attempt.begin=Mock();self.parent.return_value='999'
        with self.assertRaises(RuntimeError):controller.connect({'path':'/access-point','secured':False})
        controller.attempt.begin.assert_not_called()
    def test_disabled_checks_keep_native_recovery_open_but_refuse_switch_before_checkpoint(self):
        self.manager.values['ConnectivityCheckEnabled']=False
        controller=self.create();self.assertTrue(controller.can_supervise());self.assertFalse(controller.can_launch())
        controller.attempt.begin=Mock()
        with self.assertRaises(RuntimeError):controller.connect({'path':'/access-point','secured':False})
        controller.attempt.begin.assert_not_called();controller.cancel()
    def test_missing_connectivity_metadata_does_not_prevent_native_close_and_recovery(self):
        del self.manager.values['ConnectivityCheckAvailable']
        controller=self.create();self.assertTrue(controller.can_supervise());self.assertFalse(controller.can_launch());controller.cancel()
    def test_no_browser_or_keep_is_automatically_started_on_resume(self):
        record=handoff_state.AttemptRecord(1,':1.42',BOOT,CHECK,DEVICE,ACTIVE,100000,300,350)
        self.value['resume']=asdict(record);controller=self.create()
        self.assertEqual(controller.flow.state,'connecting');self.assertFalse(controller.requested)
        self.assertFalse(controller.store.path.exists());self.assertEqual(self.manager.calls,[])
        self.assertEqual(controller.check(),'needs-sign-in')
        self.assertFalse(any(name=='CheckpointDestroy' for name,_ in self.manager.calls))
    def test_stale_resume_disables_mutation_but_keeps_close_available(self):
        self.value['resume']=asdict(handoff_state.AttemptRecord(1,':1.99',BOOT,CHECK,DEVICE,ACTIVE,100000,300,350))
        controller=self.create();self.assertTrue(controller.recovery_needed)
        with self.assertRaises(ValueError):controller.connect({'path':'/access-point','secured':False})
        controller.cancel();self.assertEqual(self.manager.calls,[])
    def test_ready_wifi_is_kept_only_by_explicit_native_keep(self):
        controller=self.active();self.manager.values['Ip4Connectivity']=4
        self.assertEqual(controller.check(),'ready-to-keep');self.assertEqual(len(self.manager.checkpoints),1)
        controller.keep();self.assertEqual(controller.flow.state,'complete');self.assertEqual(self.manager.checkpoints,[])
        count=len(self.manager.calls);controller.cancel();self.assertEqual(len(self.manager.calls),count)
    def test_pending_handoff_cancel_does_not_leave_request_flag_or_keep_connection(self):
        controller=self.active();controller.request_sign_in();controller.cancel()
        self.assertFalse(controller.requested);self.assertEqual(controller.flow.state,'choose')
        self.assertEqual([name for name,_ in self.manager.calls],['CheckpointRollback','CheckpointDestroy'])
    def test_public_admission_and_false_readiness_are_refused(self):
        self.value['ready']=False
        with self.assertRaises(ValueError):self.create()
        self.value['ready']=True;controller=self.create()
        (self.directory/'admission.json').chmod(0o644)
        with self.assertRaises(ValueError):native.NativeController(self.manager,self.directory,clock=self.clock)

if __name__=='__main__':unittest.main()
