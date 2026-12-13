import json,os,socket,tempfile,threading,time,unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import controller_lease as module
from selected_session import AttemptIdentity

IDENTITY=AttemptIdentity('/org/freedesktop/NetworkManager/Checkpoint/1','/org/freedesktop/NetworkManager/Devices/2','/org/freedesktop/NetworkManager/ActiveConnection/3')

class ReplyTests(unittest.TestCase):
    def test_duplicate_extra_and_rejected_response_fields_fail_closed(self):
        for value in [b'{"ready":true,"ready":false,"socket":"x"}\n',b'{"ready":true,"socket":"x","extra":1}\n',b'{"ready":false}\n',b'{"ready":true,"socket":"x"}\nextra',b'x'*1025]:
            with self.subTest(value=value[:50]):
                left,right=socket.socketpair()
                try:
                    right.sendall(value);right.shutdown(socket.SHUT_WR)
                    with self.assertRaises(ValueError):module.response(left)
                finally:left.close();right.close()

@unittest.skipUnless(os.name=='posix' and os.geteuid()==0,'root regular-file/Unix control lease fixtures')
class ControllerLeaseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir='/root');self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.runtime=self.root/'broker';self.runtime.mkdir(mode=0o700);self.uid=12345;os.chown(self.runtime,self.uid,self.uid)
        self.path=self.runtime/('egress-'+'a'*48+'.sock')
        self.egress=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.egress.bind(str(self.path));self.path.chmod(0o666);os.chown(self.path,self.uid,self.uid)
        self.control=self.root/'control.sock';self.listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.listener.bind(str(self.control));self.control.chmod(0o600);self.listener.listen(2);self.listener.settimeout(2)
        self.stack=ExitStack();self.addCleanup(self.stack.close);self.stack.enter_context(patch.object(module,'CONTROL',self.control));self.stack.enter_context(patch.object(module,'RUNTIME',self.runtime))
        self.connections=[];self.requests=[];self.reply_path=str(self.path);self.finished=threading.Event();self.worker=None
        self.clock=[time.monotonic()]
        self.lease=module.ControllerLease(IDENTITY,broker_uid=self.uid,attempt_deadline=self.clock[0]+300,clock=lambda:self.clock[0])
        self.addCleanup(self.cleanup)
    def server(self):
        try:
            peer,_=self.listener.accept();self.connections.append(peer);peer.settimeout(3);data=bytearray()
            while not data.endswith(b'\n'):data.extend(peer.recv(4096))
            self.requests.append(json.loads(data));peer.sendall((json.dumps({'ready':True,'socket':self.reply_path})+'\n').encode())
            peer.recv(1)
        except OSError:pass
        finally:self.finished.set()
    def start(self):
        self.worker=threading.Thread(target=self.server,daemon=True);self.worker.start()
    def cleanup(self):
        self.lease.close();self.listener.close();self.egress.close()
        for peer in self.connections:peer.close()
        if self.worker is not None:self.worker.join(2)
    def test_held_control_sends_only_identity_and_closing_revokes_without_unlink(self):
        self.start();self.assertIs(self.lease.open(),self.lease);self.assertTrue(self.lease.check())
        self.assertEqual(self.requests,[{'checkpoint':IDENTITY.checkpoint,'device':IDENTITY.device,'active':IDENTITY.active}])
        self.assertEqual(self.lease.deadline,self.clock[0]+270)
        self.lease.close();self.assertTrue(self.finished.wait(1));self.assertTrue(self.path.exists())
    def test_controller_deadline_closes_control(self):
        self.start();self.lease.open();self.clock[0]+=271
        with self.assertRaisesRegex(ValueError,'ended'):self.lease.check()
        self.assertTrue(self.finished.wait(1));self.assertIsNone(self.lease.control)
    def test_broker_disconnect_revokes_lease(self):
        self.start();self.lease.open();self.connections[0].shutdown(socket.SHUT_RDWR);self.connections[0].close()
        with self.assertRaisesRegex(ValueError,'revoked'):self.lease.check()
        self.assertTrue(self.lease.closed)
    def test_wrong_egress_directory_is_never_accepted(self):
        self.reply_path='/srv/photos/egress-'+'a'*48+'.sock';self.start()
        with self.assertRaisesRegex(ValueError,'fixed-per-attempt'):self.lease.open()
        self.assertTrue(self.finished.wait(1));self.assertTrue(self.lease.closed)
    def test_wrong_egress_owner_is_never_accepted(self):
        os.chown(self.path,0,0);self.start()
        with self.assertRaisesRegex(ValueError,'dedicated-broker-egress'):self.lease.open()
        self.assertTrue(self.lease.closed)
    def test_socket_replacement_revokes_instead_of_mounting_new_attempt(self):
        self.start();self.lease.open();self.path.unlink();other=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.addCleanup(other.close);other.bind(str(self.path));self.path.chmod(0o666);os.chown(self.path,self.uid,self.uid)
        with self.assertRaisesRegex(ValueError,'replaced'):self.lease.check()
        self.assertTrue(self.lease.closed)
    def test_world_accessible_control_refused_before_connection(self):
        self.control.chmod(0o666)
        with self.assertRaisesRegex(ValueError,'root-control'):self.lease.open()
        self.assertEqual(self.requests,[])
    def test_root_broker_and_unbounded_attempt_are_refused(self):
        with self.assertRaisesRegex(ValueError,'dedicated-host'):module.ControllerLease(IDENTITY,broker_uid=0,attempt_deadline=time.monotonic()+30)
        with self.assertRaisesRegex(ValueError,'finite-existing'):module.ControllerLease(IDENTITY,broker_uid=self.uid,attempt_deadline=time.monotonic()+301)
    def test_reopen_after_cancellation_is_refused(self):
        self.lease.close()
        with self.assertRaisesRegex(ValueError,'one-controller'):self.lease.open()

if __name__=='__main__':unittest.main()
