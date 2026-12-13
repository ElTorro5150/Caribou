import copy,json,os,stat,tempfile,unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import install_connectivity_check as setup

class Manager:
    def __init__(self):
        self.calls=[];self.version='1.42.4';self.baseline={'available':False,'enabled':False,'uri':''}
        self.active={'wlan0':[100,'/active/1'],'eth0':[100,'/active/2']}
        self.refuse=False;self.reload_failure=False;self.check_failure=False;self.change_active=False;self.states=[4,4]
    def get(self,*args):return self.version
    def snapshot(self):return copy.deepcopy(self.active)
    def checks(self):
        if setup.TARGET.exists() and not self.refuse:return {'available':True,'enabled':True,'uri':setup.URI}
        return dict(self.baseline)
    def reload(self):
        self.calls.append(('Reload',1))
        if self.change_active:self.active['wlan0']=[30,'/']
        if self.reload_failure:
            self.reload_failure=False;raise RuntimeError('synthetic one-shot reload failure')
    def call(self,name,signature,values,timeout):
        self.calls.append((name,values))
        if self.check_failure:raise TimeoutError('synthetic check timeout')
    def wifi_states(self):return self.states

@unittest.skipUnless(os.name=='posix' and os.geteuid()==0,'root regular-file connectivity installer fixtures')
class ConnectivitySetupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir='/root');self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);self.stack=ExitStack();self.addCleanup(self.stack.close)
        target=root/'conf.d';target.mkdir(mode=0o755)
        for name,path in [('TARGET',target/'owned.conf'),('STATE',root/'state'),('JOURNAL',root/'state/operation.json'),('STATUS',root/'public.json')]:
            self.stack.enter_context(patch.object(setup,name,path))
        self.manager=Manager()
    def phase(self):return json.loads(setup.JOURNAL.read_text())['phase']
    def test_success_publishes_only_exact_debian_file_and_never_restarts_or_activates(self):
        setup.install(self.manager)
        self.assertEqual(setup.read(setup.TARGET),setup.CONFIG)
        self.assertEqual(stat.S_IMODE(setup.TARGET.stat().st_mode),0o644)
        self.assertEqual(stat.S_IMODE(setup.STATE.stat().st_mode),0o700)
        self.assertEqual(self.phase(),'committed')
        self.assertEqual(self.manager.calls,[('Reload',1),('CheckConnectivity',())])
    def test_poststop_keeps_committed_file_and_explicit_restore_removes_only_ours(self):
        setup.install(self.manager);setup.recover(self.manager);self.assertTrue(setup.TARGET.exists())
        setup.recover(self.manager,restore=True);self.assertFalse(setup.TARGET.exists());self.assertEqual(self.phase(),'restored')
    def test_existing_config_preserved(self):
        setup.TARGET.write_bytes(b'owner configuration')
        with self.assertRaises(ValueError):setup.install(self.manager)
        self.assertEqual(setup.TARGET.read_bytes(),b'owner configuration');self.assertEqual(self.manager.calls,[])
    def test_existing_state_and_target_symlink_refused(self):
        setup.TARGET.symlink_to('/etc/passwd')
        with self.assertRaises(ValueError):setup.install(self.manager)
        self.assertFalse(setup.STATE.exists())
    def test_preexisting_private_checks_not_overridden(self):
        self.manager.baseline['uri']='http://owner.example/probe'
        with self.assertRaises(ValueError):setup.install(self.manager)
        self.assertFalse(setup.STATE.exists())
    def test_unreviewed_version_refused_before_any_write(self):
        self.manager.version='9.0'
        with self.assertRaises(ValueError):setup.install(self.manager)
        self.assertFalse(setup.STATE.exists())
    def test_failed_reload_recovers_without_restart(self):
        self.manager.reload_failure=True
        with self.assertRaises(RuntimeError):setup.install(self.manager)
        self.assertFalse(setup.TARGET.exists());self.assertEqual(self.phase(),'restored')
        self.assertEqual(self.manager.calls,[('Reload',1),('Reload',1)])
    def test_unavailable_effective_checks_roll_back(self):
        self.manager.refuse=True
        with patch.object(setup.time,'monotonic',side_effect=[0,4]):
            with self.assertRaises(ValueError):setup.install(self.manager)
        self.assertFalse(setup.TARGET.exists());self.assertEqual(self.phase(),'restored')
    def test_changed_active_network_does_not_claim_success(self):
        self.manager.change_active=True
        with self.assertRaises(ValueError):setup.install(self.manager)
        self.assertFalse(setup.TARGET.exists());self.assertEqual(self.phase(),'restored')
    def test_check_timeout_does_not_remove_valid_configuration(self):
        self.manager.check_failure=True;setup.install(self.manager)
        self.assertEqual(self.phase(),'committed');self.assertFalse(json.loads(setup.STATUS.read_text())['checkCompleted'])
    def test_invalid_wifi_states_refuse_commit(self):
        self.manager.states=[True,4]
        with self.assertRaises(ValueError):setup.install(self.manager)
        self.assertEqual(self.phase(),'restored')
    def test_exclusive_atomic_publication_does_not_overwrite_racing_file(self):
        setup.TARGET.write_bytes(b'owner file')
        with self.assertRaises(OSError):setup.create_config()
        self.assertEqual(setup.TARGET.read_bytes(),b'owner file')
        self.assertEqual([p.name for p in setup.TARGET.parent.iterdir()],[setup.TARGET.name])
    def test_recovery_of_publication_before_journal_phase_update(self):
        setup.STATE.mkdir(mode=0o700);setup.atomic(setup.JOURNAL,{'schema':1,'phase':'prepared'})
        setup.create_config();setup.recover(self.manager)
        self.assertFalse(setup.TARGET.exists());self.assertEqual(self.phase(),'restored')
    def test_recovery_refuses_replaced_file(self):
        setup.install(self.manager);setup.TARGET.write_bytes(b'owner changed this')
        with self.assertRaises(ValueError):setup.recover(self.manager,restore=True)
        self.assertEqual(setup.TARGET.read_bytes(),b'owner changed this')
    def test_poststop_removes_owned_file_even_if_daemon_has_disappeared(self):
        setup.STATE.mkdir(mode=0o700);setup.atomic(setup.JOURNAL,{'schema':1,'phase':'prepared'})
        setup.create_config()
        with patch.object(setup,'Manager',side_effect=RuntimeError('synthetic daemon unavailable')):
            with self.assertRaises(RuntimeError):setup.recover(None)
        self.assertFalse(setup.TARGET.exists())
        self.assertEqual(self.phase(),'prepared') # No false claim that live reload completed.
    def test_non_root_code_and_unsafe_parent_refused(self):
        setup.TARGET.parent.chmod(0o777)
        with self.assertRaises(ValueError):setup.install(self.manager)
        self.assertFalse(setup.STATE.exists())

if __name__=='__main__':unittest.main()
