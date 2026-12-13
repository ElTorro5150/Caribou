import os,socket,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
from browser_bridge import BrowserBridge

@unittest.skipUnless(hasattr(socket,'SO_PEERCRED'),'Linux Unix socket peer credentials')
class BrowserBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'egress.sock'
        self.server=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.server.bind(str(self.path));self.path.chmod(0o666);self.server.listen(16);self.server.settimeout(.2)
        self.stop=threading.Event();self.received=[];self.upstreams=[];self.hold=False;self.workers=[]
        self.bridge=BrowserBridge(self.path,broker_uid=os.getuid(),deadline=time.monotonic()+30)
        self.thread=threading.Thread(target=self.accept,daemon=True);self.thread.start();self.addCleanup(self.cleanup)
    def accept(self):
        while not self.stop.is_set():
            try:peer,_=self.server.accept()
            except socket.timeout:continue
            except OSError:return
            self.upstreams.append(peer)
            def serve(peer):
                try:
                    peer.settimeout(3);data=peer.recv(8192);self.received.append(data)
                    if self.hold:
                        while peer.recv(1024):pass
                    else:peer.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nOK')
                except OSError:pass
                finally:peer.close()
            thread=threading.Thread(target=serve,args=(peer,),daemon=True);self.workers.append(thread);thread.start()
    def cleanup(self):
        self.stop.set();self.bridge.close();self.server.close()
        for peer in self.upstreams:peer.close()
        self.thread.join(1)
        for thread in self.workers:thread.join(1)
    def client(self):
        peer=socket.create_connection(('127.0.0.1',8877),timeout=2);self.addCleanup(peer.close);return peer
    def wait(self,predicate):
        until=time.monotonic()+2
        while not predicate() and time.monotonic()<until:time.sleep(.01)
        self.assertTrue(predicate())
    def test_real_loopback_request_uses_only_authenticated_unix_egress(self):
        self.bridge.start();peer=self.client();request=b'GET http://example.com/login HTTP/1.1\r\nHost: example.com\r\n\r\n';peer.sendall(request)
        result=bytearray()
        while True:
            data=peer.recv(4096)
            if not data:break
            result.extend(data)
        self.assertTrue(result.endswith(b'OK'));self.assertEqual(self.received,[request])
    def test_wrong_unix_peer_is_rejected_before_forwarding_page_data(self):
        with patch('browser_bridge.peer_uid',return_value=os.getuid()+1):
            self.bridge.start();peer=self.client();peer.sendall(b'GET http://example.com/ HTTP/1.1\r\nHost: example.com\r\n\r\n')
            try:reply=peer.recv(4096)
            except ConnectionResetError:reply=b''
            self.assertEqual(reply,b'')
            self.wait(lambda:len(self.received)>0)
            self.assertEqual(self.received,[b''])
    def test_replaced_socket_inode_is_refused(self):
        self.path.unlink();other=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.addCleanup(other.close);other.bind(str(self.path));other.listen(1)
        with self.assertRaisesRegex(ValueError,'replaced'):self.bridge.connect()
        self.assertEqual(self.received,[])
    def test_close_terminates_active_connections_and_workers(self):
        self.hold=True;self.bridge.start();peer=self.client();peer.sendall(b'hello');self.wait(lambda:self.received==[b'hello'])
        self.bridge.close()
        self.assertEqual(peer.recv(4096),b'');self.assertTrue(all(not worker.is_alive() for worker in self.bridge.workers))
    def test_deadline_closes_active_connections_without_external_controller(self):
        clock=[time.monotonic()];self.bridge.clock=lambda:clock[0]
        self.hold=True;self.bridge.start();peer=self.client();peer.sendall(b'hello');self.wait(lambda:self.received==[b'hello'])
        clock[0]=self.bridge.deadline+1
        self.assertEqual(peer.recv(4096),b'');self.assertTrue(self.bridge.closed.is_set())
    def test_eight_active_clients_are_bounded(self):
        self.hold=True;self.bridge.start()
        clients=[self.client() for _ in range(8)]
        for peer in clients:peer.sendall(b'hold')
        self.wait(lambda:len(self.received)==8)
        rejected=self.client();self.assertEqual(rejected.recv(4096),b'')
        self.assertEqual(self.bridge.accepted,8)
    def test_unsafe_socket_mode_and_unbounded_lifetime_refused(self):
        self.path.chmod(0o777)
        with self.assertRaisesRegex(ValueError,'mounted-per-attempt'):BrowserBridge(self.path,broker_uid=os.getuid(),deadline=time.monotonic()+30)
        self.path.chmod(0o666)
        with self.assertRaisesRegex(ValueError,'bounded-browser'):BrowserBridge(self.path,broker_uid=os.getuid(),deadline=time.monotonic()+301)
    def test_restart_after_close_refused(self):
        self.bridge.start();self.bridge.close()
        with self.assertRaisesRegex(ValueError,'one-browser'):self.bridge.start()

if __name__=='__main__':unittest.main()
