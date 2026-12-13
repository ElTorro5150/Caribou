import sys,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'network-pilot'))
from stable_manager import StableManager
class Reply:
    def __init__(self,value):self.value=value
    def unpack(self):return self.value
class Bus:
    def __init__(self):self.current=':1.42';self.calls=[]
    def call_sync(self,*args):
        self.calls.append(args)
        return Reply((self.current,)) if args[3]=='GetNameOwner' else Reply(('synthetic-result',))
class StableManagerTests(unittest.TestCase):
    def setUp(self):
        self.manager=object.__new__(StableManager);self.manager.bus=Bus();self.manager.unique_owner=':1.42'
        self.manager.Gio=SimpleNamespace(DBusCallFlags=SimpleNamespace(NO_AUTO_START=77))
        self.manager.GLib=SimpleNamespace(Variant=lambda signature,values:(signature,values))
    def test_calls_only_pinned_unique_owner_without_daemon_autoactivation(self):
        self.assertEqual(self.manager.call('/path','iface','method','()',()),('synthetic-result',))
        self.assertEqual(self.manager.bus.calls[-1][0],':1.42')
        self.assertTrue(all(call[6]==77 for call in self.manager.bus.calls))
    def test_replacement_is_rejected_before_any_controller_method(self):
        self.manager.bus.current=':1.43'
        with self.assertRaises(ValueError):self.manager.call('/path','iface','CheckpointDestroy','(o)',('/checkpoint',))
        self.assertEqual([call[3] for call in self.manager.bus.calls],['GetNameOwner'])
    def test_connectivity_check_has_bounded_longer_timeout(self):
        self.manager.call('/path','iface','CheckConnectivity','()',())
        self.assertEqual(self.manager.bus.calls[-1][7],25000)
    def test_well_known_name_cannot_be_accepted_as_unique_owner(self):
        self.manager.bus.current='org.freedesktop.NetworkManager'
        with self.assertRaises(ValueError):self.manager.owner()
if __name__=='__main__':unittest.main()
