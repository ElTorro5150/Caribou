import json,os,socket,tempfile,threading,time,unittest
from pathlib import Path
from broker_server import BrokerServer,SessionBudget,control_request

REQUEST={'checkpoint':'/org/freedesktop/NetworkManager/Checkpoint/1',
         'device':'/org/freedesktop/NetworkManager/Devices/2',
         'active':'/org/freedesktop/NetworkManager/ActiveConnection/3'}

class Lease:
    clock=staticmethod(time.monotonic)
    def __init__(self,*args):self.deadline=time.monotonic()+30;self.closed=False
    def selected(self):return not self.closed and time.monotonic()<self.deadline
    def close(self):self.closed=True

class Gate:
    def __init__(self):self.opened=0
    def open(self,request):
        self.opened+=1;client,server=socket.socketpair()
        def response():
            try:server.recv(8192);server.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nOK')
            finally:server.close()
        threading.Thread(target=response,daemon=True).start();return client

@unittest.skipUnless(hasattr(socket,'SO_PEERCRED'),'Linux Unix peer credentials')
class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.directory=Path(self.temp.name);self.directory.chmod(0o700)
        self.leases=[];self.gate=Gate();self.connections=[];self.threads=[]
        def factory(*args):
            lease=Lease();self.leases.append(lease);return lease
        self.broker=BrokerServer(self.directory,None,browser_uid=os.getuid(),controller_uid=os.getuid(),
                                 lease_factory=factory,gate_factory=lambda lease:self.gate)
    def tearDown(self):
        for connection in self.connections:connection.close()
        for thread in self.threads:thread.join(2)
        self.temp.cleanup()
    def control(self,request=None):
        client,server=socket.socketpair();client.settimeout(2);self.connections.append(client)
        thread=threading.Thread(target=self.broker.control,args=(server,),daemon=True);self.threads.append(thread);thread.start()
        client.sendall((json.dumps(REQUEST if request is None else request)+'\n').encode())
        data=bytearray()
        while not data.endswith(b'\n'):data.extend(client.recv(4096))
        return client,json.loads(data),thread
    def browser(self,path):
        client=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);client.settimeout(2)
        try:client.connect(path)
        except BaseException:client.close();raise
        self.connections.append(client);return client
    def test_live_unix_relay_is_peer_checked_and_removed_on_controller_disconnect(self):
        control,reply,thread=self.control();self.assertTrue(reply['ready'])
        path=Path(reply['socket']);self.assertEqual(path.parent,self.directory)
        self.assertEqual(path.stat().st_mode&0o777,0o666)
        client=self.browser(str(path));client.sendall(b'GET http://example.com/login HTTP/1.1\r\nHost: example.com\r\n\r\n')
        data=bytearray()
        while True:
            part=client.recv(4096)
            if not part:break
            data.extend(part)
        self.assertIn(b'200 OK',data);self.assertTrue(data.endswith(b'OK'));self.assertEqual(self.gate.opened,1)
        control.close();thread.join(2);self.assertFalse(thread.is_alive());self.assertTrue(self.leases[0].closed);self.assertFalse(path.exists())
    def test_new_attempt_cannot_be_reached_through_retired_socket_name(self):
        first,reply,thread=self.control();old=reply['socket'];first.close();thread.join(2)
        second,reply2,thread2=self.control();self.assertNotEqual(old,reply2['socket']);self.assertFalse(Path(old).exists())
        with self.assertRaises(OSError):self.browser(old)
    def test_second_controller_cannot_replace_an_active_lease(self):
        first,reply,thread=self.control();second,reply2,thread2=self.control()
        self.assertEqual(reply2,{'ready':False});thread2.join(2);self.assertEqual(len(self.leases),1)
        self.assertFalse(self.leases[0].closed);self.assertTrue(Path(reply['socket']).exists())
    def test_wrong_controller_peer_and_credentials_or_address_injection_refused(self):
        self.broker.controller_uid=os.getuid()+1
        client,server=socket.socketpair();self.connections.append(client);client.settimeout(2)
        self.broker.control(server);self.assertEqual(json.loads(client.recv(1024)),{'ready':False});self.assertEqual(self.leases,[])
        self.broker.controller_uid=os.getuid()
        for extra in ['password','dns','gateway','deadline','interface','url']:
            _,reply,thread=self.control(dict(REQUEST,**{extra:'UNTRUSTED'}));thread.join(2)
            self.assertFalse(reply['ready']);self.assertEqual(self.leases,[])
    def test_wrong_browser_peer_cannot_open_upstream(self):
        self.broker.browser_uid=os.getuid()+1
        control,reply,thread=self.control();client=self.browser(reply['socket'])
        self.assertIn(b'502',client.recv(4096));self.assertEqual(self.gate.opened,0)
    def test_controller_close_interrupts_an_incomplete_browser_request(self):
        control,reply,thread=self.control();client=self.browser(reply['socket']);client.sendall(b'GET ')
        control.close();thread.join(2);self.assertFalse(thread.is_alive())
        try:
            data=client.recv(4096);self.assertTrue(data==b'' or data.startswith(b'HTTP/1.1 502'))
        except (ConnectionResetError,BrokenPipeError):pass
        self.assertEqual(self.gate.opened,0)
    def test_extra_control_bytes_cancel_lease(self):
        control,reply,thread=self.control();control.sendall(b'X');thread.join(2)
        self.assertTrue(self.leases[0].closed);self.assertFalse(Path(reply['socket']).exists())
    def test_shared_budget_closes_lease(self):
        lease=Lease();budget=SessionBudget(lease,maximum=4);budget.account(3)
        with self.assertRaises(ValueError):budget.account(2)
        self.assertFalse(lease.selected())
    def test_control_json_duplicate_fields_refused(self):
        client,server=socket.socketpair();self.connections.extend([client,server])
        client.sendall(b'{"device":"a","device":"b","checkpoint":"c","active":"d"}\n')
        with self.assertRaises(ValueError):control_request(server)

if __name__=='__main__':unittest.main()
