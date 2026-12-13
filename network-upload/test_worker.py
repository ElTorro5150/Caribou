import os,socket,struct,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch,Mock
import worker
class Peer:
    def __init__(self,chunks,uid=0):self.chunks=list(chunks);self.uid=uid;self.reads=0
    def settimeout(self,value):pass
    def getsockopt(self,*args):return struct.pack('3i',123,self.uid,0)
    def recv(self,size):self.reads+=1;return self.chunks.pop(0) if self.chunks else b''
@unittest.skipUnless(hasattr(socket,'SO_PEERCRED'),'Linux peer credentials required')
class ProtocolTests(unittest.TestCase):
    def test_only_three_fixed_root_actions_accepted(self):
        for action in ('status','start','stop'):self.assertEqual(worker.receive(Peer([action.encode(),b'\n'])),action)
    def test_nonroot_refused_before_request_read(self):
        p=Peer([b'start\n'],1000)
        with self.assertRaises(PermissionError):worker.receive(p)
        self.assertEqual(p.reads,0)
    def test_arguments_second_command_and_oversize_refused(self):
        for raw in (b'start other\n',b'start\nstop\n',b'x'*17,b'start'):
            with self.subTest(raw=raw),self.assertRaises(ValueError):worker.receive(Peer([raw]))
class ControllerTests(unittest.TestCase):
    def test_only_explicit_start_creates_worker_and_duplicate_start_ignored(self):
        c=worker.Controller()
        with patch.object(worker.threading,'Thread') as thread:
            self.assertEqual(c.command('status'),{'state':'idle'});thread.assert_not_called()
            self.assertEqual(c.command('stop'),{'state':'idle'});thread.assert_not_called()
            self.assertEqual(c.command('start'),{'state':'starting'});self.assertEqual(thread.call_count,1)
            c.command('start');self.assertEqual(thread.call_count,1)
    def test_password_returned_only_in_current_active_window(self):
        c=worker.Controller();c.password='SyntheticPhonePassword24';c.deadline=200
        with patch.object(worker.time,'monotonic',return_value=100):
            for state in ('idle','starting','stopping','stopped','needs-review'):
                c.state=state;self.assertNotIn('password',c.snapshot())
            c.state='active';self.assertEqual(c.snapshot()['password'],c.password)
        with patch.object(worker.time,'monotonic',return_value=201):self.assertNotIn('password',c.snapshot())
    def test_failed_worker_hides_details_and_does_not_claim_stopped(self):
        c=worker.Controller();c.password='SyntheticPhonePassword24'
        with patch.object(worker,'SessionManager',side_effect=ValueError('MUST NEVER APPEAR IN RESPONSE')):c.run()
        self.assertEqual(c.snapshot(),{'state':'needs-review'});self.assertIsNone(c.password)
    def test_stop_sets_event_and_never_activates(self):
        c=worker.Controller()
        with patch.object(worker,'SessionManager') as manager:c.command('stop');manager.assert_not_called()
        self.assertTrue(c.stop.is_set())
    def test_unknown_command_has_no_side_effect(self):
        c=worker.Controller()
        with self.assertRaises(ValueError):c.command('start;reboot')
        self.assertEqual(c.state,'idle');self.assertIsNone(c.thread)
    def test_status_socket_does_not_require_or_start_network_services(self):
        unit=(Path(__file__).parent/'steve-upload-wifi.service').read_text()
        self.assertNotIn('Requires=NetworkManager',unit)
        self.assertNotIn('Wants=NetworkManager',unit)
    def test_no_socket_activation_refused_before_binding(self):
        with patch.dict(os.environ,{},clear=True),patch.object(worker.socket,'socket') as sock:
            with self.assertRaises(ValueError):worker.activated_socket()
            sock.assert_not_called()
if __name__=='__main__':unittest.main()
