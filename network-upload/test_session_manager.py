import unittest
from session_manager import SessionManager
from manager import NM,ROOT
DEVICE=ROOT+'/Devices/2'
ACTIVE=ROOT+'/ActiveConnection/3'
PROFILE=ROOT+'/Settings/4'
CHECKPOINT=ROOT+'/Checkpoint/1'
class Fake(SessionManager):
    def __init__(self,state=30,active='/',checkpoints=()):
        self.owner=':1.2';self.state=state;self.active=active;self.checkpoints=list(checkpoints);self.calls=[]
    def device(self,name):
        if name!='wlan0':raise AssertionError('Must not require Ethernet')
        return DEVICE
    def get(self,path,interface,name):
        values={(DEVICE,'Interface'):'wlan0',(ROOT,'Checkpoints'):self.checkpoints,
          (DEVICE,'WirelessCapabilities'):0x40,(DEVICE,'State'):self.state,
          (DEVICE,'ActiveConnection'):self.active,(ACTIVE,'Connection'):PROFILE,
          (DEVICE,'Mode'):3}
        return values[path,name]
    def method(self,name,signature,values):
        self.calls.append(name)
        if name!='CheckpointRollback':raise AssertionError('Unexpected mutation')
        self.checkpoints=[];self.state=30;self.active='/'
        return ({DEVICE:0},)
class SessionTests(unittest.TestCase):
    def test_offline_admission_requires_no_ethernet_or_saved_profile(self):
        m=Fake();self.assertEqual(m.preflight(),{'owner':':1.2','device':DEVICE,'original':None});self.assertEqual(m.calls,[])
    def test_connected_admission_retains_exact_original_identity(self):
        self.assertEqual(Fake(100,ACTIVE).preflight()['original'],PROFILE)
    def test_busy_unavailable_disabled_radio_refused(self):
        for state in (0,10,20,40,50,60,70,80,90,110,120):
            with self.subTest(state=state),self.assertRaises(ValueError):Fake(state).preflight()
    def test_other_checkpoint_refused_without_mutation(self):
        m=Fake(checkpoints=[CHECKPOINT])
        with self.assertRaisesRegex(ValueError,'other-network'):m.preflight()
        self.assertEqual(m.calls,[])
    def test_inconsistent_disconnected_identity_refused(self):
        with self.assertRaisesRegex(ValueError,'disconnected-radio'):Fake(30,ACTIVE).preflight()
    def test_offline_rollback_consumes_checkpoint_and_confirms_disconnected(self):
        m=Fake(100,ACTIVE,[CHECKPOINT]);m.restore({'owner':m.owner,'device':DEVICE,'original':None,'checkpoint':CHECKPOINT})
        self.assertEqual(m.calls,['CheckpointRollback']);self.assertEqual(m.state,30)
    def test_offline_recovery_after_native_rollback_is_read_only(self):
        m=Fake();m.restore({'owner':m.owner,'device':DEVICE,'original':None,'checkpoint':CHECKPOINT});self.assertEqual(m.calls,[])
    def test_monitor_refuses_changed_active_connection_without_ethernet(self):
        m=Fake(100,ACTIVE)
        m.assert_active({'device':DEVICE,'apActive':ACTIVE})
        with self.assertRaisesRegex(ValueError,'trial-link-changed'):m.assert_active({'device':DEVICE,'apActive':ROOT+'/ActiveConnection/99'})
if __name__=='__main__':unittest.main()
