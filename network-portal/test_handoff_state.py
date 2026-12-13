import json,os,sys,tempfile,unittest
from dataclasses import asdict,replace
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'network-pilot'))
from handoff_state import AttemptRecord,HandoffStore,NM,ROOT
from portal_flow import PortalFlow

BOOT='11111111-2222-3333-4444-555555555555'
CHECK=ROOT+'/Checkpoint/1';DEVICE=ROOT+'/Devices/2';ACTIVE=ROOT+'/ActiveConnection/3'
class Manager:
    def __init__(self):
        self.unique=':1.42';self.created=100000;self.timeout=300;self.device=DEVICE;self.active=ACTIVE
        self.checkpoints=[CHECK];self.values={'IpInterface':'wlan0','State':100,'Ip4Connectivity':2,'Ip6Connectivity':1};self.calls=[]
    def owner(self):return self.unique
    def property(self,path,interface,name):
        if interface==NM+'.Checkpoint':return {'Created':self.created,'RollbackTimeout':self.timeout,'Devices':[self.device]}[name]
        if name=='Checkpoints':return list(self.checkpoints)
        if interface==NM+'.Connection.Active':return 2
        if name=='ActiveConnection':return self.active
        return self.values[name]
    def manager(self,method,signature,values):
        self.calls.append((method,values))
        if method=='CheckConnectivity':return (4,) # Ethernet works even while selected Wi-Fi is captive.
        if method=='CheckpointRollback':return ({DEVICE:0},)
        if method=='CheckpointDestroy':self.checkpoints=[];return ()
class Browser:
    def can_launch(self):return True
    def open(self):pass
    def close(self):pass

class RecordTests(unittest.TestCase):
    def setUp(self):
        self.manager=Manager();self.clock=lambda:50;self.boottime=lambda:100
        self.attempt=SimpleNamespace(manager=self.manager,checkpoint=CHECK,device=DEVICE,active=ACTIVE,deadline=350,selected_active=lambda:True)
        self.record=AttemptRecord.capture(self.attempt,boot=BOOT,clock=self.clock,boottime=self.boottime)
    def resume(self):return self.record.resume(self.manager,boot=BOOT,clock=self.clock,boottime=self.boottime)
    def test_capture_has_only_metadata_and_does_not_mutate_network(self):
        self.assertEqual(set(asdict(self.record)),{'schema','owner','boot','checkpoint','device','active','created','timeout','deadline'})
        self.assertEqual(self.manager.calls,[]);self.assertEqual(self.record.deadline,350)
    def test_unknown_credential_url_or_profile_fields_refused(self):
        for key in ['password','ssid','url','profile']:
            value=asdict(self.record);value[key]='must-not-cross-display-handoff'
            with self.assertRaises(ValueError):AttemptRecord.parse(value,clock=self.clock)
    def test_bad_identity_or_nonfinite_deadline_refused(self):
        for value in [replace(self.record,deadline=float('nan')),replace(self.record,deadline=float('inf')),replace(self.record,deadline=351),
                      replace(self.record,checkpoint='/arbitrary'),replace(self.record,timeout=True),replace(self.record,owner='org.freedesktop.NetworkManager')]:
            with self.assertRaises(ValueError):value.syntax(clock=self.clock)
    def test_daemon_or_boot_change_refused_before_resume(self):
        self.manager.unique=':1.43'
        with self.assertRaises(ValueError):self.resume()
        self.manager.unique=':1.42'
        with self.assertRaises(ValueError):self.record.resume(self.manager,boot='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',clock=self.clock,boottime=self.boottime)
        self.assertEqual(self.manager.calls,[])
    def test_expired_reused_or_extended_checkpoint_cannot_resume(self):
        for attribute,value in [('created',100001),('timeout',301),('checkpoints',[]),('device',ROOT+'/Devices/9')]:
            previous=getattr(self.manager,attribute);setattr(self.manager,attribute,value)
            with self.assertRaises(ValueError):self.resume()
            setattr(self.manager,attribute,previous)
        with self.assertRaises(ValueError):self.record.validate(self.manager,boot=BOOT,clock=lambda:351,boottime=lambda:401)
    def test_browser_done_never_keeps_and_ethernet_does_not_verify_wifi(self):
        flow=PortalFlow(self.resume(),Browser());flow.state='signing-in';flow.browser_open=True
        self.assertEqual(flow.page_closed(),'needs-sign-in')
        self.assertFalse(any(method=='CheckpointDestroy' for method,_ in self.manager.calls))
        with self.assertRaises(RuntimeError):flow.confirm()
    def test_fresh_wifi_online_check_and_explicit_keep_are_required(self):
        flow=PortalFlow(self.resume(),Browser());flow.state='signing-in';flow.browser_open=True;self.manager.values['Ip4Connectivity']=4
        self.assertEqual(flow.page_closed(),'ready-to-keep');self.assertEqual(len(self.manager.checkpoints),1)
        flow.confirm();self.assertEqual(flow.state,'complete');self.assertEqual(self.manager.checkpoints,[])
    def test_external_selected_connection_change_is_not_rolled_back(self):
        attempt=self.resume();self.manager.active=ROOT+'/ActiveConnection/9'
        with self.assertRaises(ValueError):attempt.cancel()
        self.assertEqual(self.manager.calls,[])
    def test_disconnected_original_attempt_can_still_be_cancelled(self):
        attempt=self.resume();self.manager.active='/';self.manager.values['State']=30
        attempt.cancel();self.assertIsNone(attempt.checkpoint)
        self.assertEqual([name for name,_ in self.manager.calls],['CheckpointRollback','CheckpointDestroy'])
    def test_checkpoint_change_after_resume_cannot_be_cancelled_or_kept(self):
        attempt=self.resume();self.manager.created+=1
        with self.assertRaises(ValueError):attempt.cancel()
        with self.assertRaises(ValueError):attempt.keep()
        self.assertEqual(self.manager.calls,[])

@unittest.skipUnless(os.name=='posix' and os.geteuid()==0,'root native handoff file fixtures')
class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir='/root');self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name);self.store=HandoffStore(self.directory,clock=lambda:50)
        self.record=AttemptRecord(1,':1.42',BOOT,CHECK,DEVICE,ACTIVE,100000,300,350)
    def test_phases_cannot_skip_or_replace_the_record(self):
        self.assertEqual(self.store.write(self.record),'requested')
        with self.assertRaises(ValueError):self.store.write(self.record,expected='browser-open')
        self.assertEqual(self.store.write(self.record,expected='requested'),'browser-open')
        self.assertEqual(self.store.write(self.record,expected='browser-open'),'returned')
        with self.assertRaises(ValueError):self.store.write(self.record,expected='returned')
    def test_existing_file_or_symlink_is_not_overwritten(self):
        self.store.path.symlink_to('/etc/passwd')
        with self.assertRaises(ValueError):self.store.write(self.record)
        self.assertTrue(self.store.path.is_symlink())
    def test_read_refuses_public_or_hardlinked_request(self):
        self.store.write(self.record);self.store.path.chmod(0o644)
        with self.assertRaises(ValueError):self.store.read()
        self.store.path.chmod(0o600);os.link(self.store.path,self.directory/'extra-link')
        with self.assertRaises(ValueError):self.store.read()
    def test_duplicate_or_secret_fields_in_private_file_are_refused(self):
        self.store.write(self.record)
        self.store.path.write_text('{"phase":"requested","phase":"returned","record":{}}')
        with self.assertRaises(ValueError):self.store.read()
        self.store.path.write_text(json.dumps({'phase':'requested','record':dict(asdict(self.record),password='synthetic')}))
        with self.assertRaises(ValueError):self.store.read()
    def test_changed_record_is_not_transitioned(self):
        self.store.write(self.record)
        with self.assertRaises(ValueError):self.store.write(replace(self.record,active=ROOT+'/ActiveConnection/9'),expected='requested')
        self.assertEqual(self.store.read()[0],'requested')

if __name__=='__main__':unittest.main()
