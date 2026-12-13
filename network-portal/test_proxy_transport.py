import os,socket,threading,time,unittest
from unittest.mock import Mock,patch
import proxy_transport as transport

@unittest.skipUnless(hasattr(socket,'SO_PEERCRED'),'Linux Unix peer identity')
class TransportTests(unittest.TestCase):
    def setUp(self):
        self.now=time.monotonic();self.limits=transport.TransportLimits(deadline=self.now+5,selected=lambda:True)
        self.client,self.server=socket.socketpair();self.client.settimeout(2)
        self.addCleanup(self.client.close);self.addCleanup(self.server.close)
    def launch(self,gate,uid=None):
        thread=threading.Thread(target=transport.serve_connection,args=(self.server,gate,self.limits),kwargs={'expected_uid':os.getuid() if uid is None else uid},daemon=True)
        thread.start();self.addCleanup(thread.join,3);return thread
    def test_selected_gateway_2050_get_and_post_through_real_policy(self):
        from browser_policy import AddressPolicy,ConnectionGate
        for method,body in [('GET',b''),('POST',b'agree=yes')]:
            client,server=socket.socketpair();upstream,portal=socket.socketpair()
            for peer in (client,server,upstream,portal):self.addCleanup(peer.close);peer.settimeout(3)
            policy=AddressPolicy(interface='wlan0',gateways=['10.42.0.1'],local_addresses=['10.42.0.2'],deadline=time.monotonic()+5)
            calls=[]
            def connect(address,port,interface):
                calls.append((address,port,interface));return upstream
            gate=ConnectionGate(policy,resolve=lambda name:['10.42.0.1'],connect=connect,selected=lambda:True)
            def page():
                request=b''
                while b'\r\n\r\n' not in request:request+=portal.recv(4096)
                header,received=request.split(b'\r\n\r\n',1)
                while len(received)<len(body):received+=portal.recv(4096)
                self.assertTrue(header.startswith(method.encode()+b' /login HTTP/1.1'))
                self.assertEqual(received,body)
                portal.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nAGREE');portal.shutdown(socket.SHUT_WR)
            page_thread=threading.Thread(target=page,daemon=True);page_thread.start()
            worker=threading.Thread(target=transport.serve_connection,args=(server,gate,self.limits),kwargs={'expected_uid':os.getuid()},daemon=True);worker.start()
            client.sendall((method+' http://status.client:2050/login HTTP/1.1\r\nHost: status.client:2050\r\nContent-Length: '+str(len(body))+'\r\n\r\n').encode()+body)
            response=b''
            while True:
                chunk=client.recv(4096)
                if not chunk:break
                response+=chunk
            self.assertIn(b'200 OK',response);self.assertTrue(response.endswith(b'AGREE'))
            self.assertEqual(calls,[('10.42.0.1',2050,'wlan0')]);worker.join(3);page_thread.join(3)
            self.assertFalse(worker.is_alive());self.assertFalse(page_thread.is_alive())
    def test_slow_gateway_page_can_arrive_after_five_seconds(self):
        upstream,portal=socket.socketpair();self.addCleanup(upstream.close);self.addCleanup(portal.close)
        gate=Mock();gate.open.return_value=upstream
        limits=transport.TransportLimits(deadline=time.monotonic()+12,selected=lambda:True)
        def page():
            portal.recv(4096);time.sleep(5.3)
            try:portal.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nTERMS');portal.shutdown(socket.SHUT_WR)
            except OSError:pass
        thread=threading.Thread(target=page,daemon=True);thread.start()
        worker=threading.Thread(target=transport.serve_connection,args=(self.server,gate,limits),kwargs={'expected_uid':os.getuid()},daemon=True);worker.start()
        self.client.settimeout(10);self.client.sendall(b'GET http://10.42.0.1:2050/login HTTP/1.1\r\nHost: 10.42.0.1:2050\r\n\r\n')
        data=b''
        while True:
            chunk=self.client.recv(4096)
            if not chunk:break
            data+=chunk
        worker.join(2);thread.join(2)
        self.assertIn(b'200 OK',data);self.assertTrue(data.endswith(b'TERMS'));self.assertFalse(worker.is_alive())
    def test_failure_diagnostics_do_not_expose_exception_or_url(self):
        import io,contextlib,json
        gate=Mock();gate.open.side_effect=ValueError('PRIVATE-TOKEN-DO-NOT-LOG')
        captured=io.StringIO()
        with contextlib.redirect_stdout(captured):
            self.launch(gate);self.client.sendall(b'GET http://portal.example/login?secret=PRIVATE-TOKEN-DO-NOT-LOG HTTP/1.1\r\nHost: portal.example\r\n\r\n')
            self.assertIn(b'502',self.client.recv(1024))
        log=captured.getvalue();self.assertNotIn('PRIVATE-TOKEN',log);self.assertNotIn('portal.example',log)
        value=json.loads(log.split('STEVE_PORTAL_TRANSPORT_FAILURE ',1)[1])
        self.assertEqual(set(value),{'phase','category','responseStarted'});self.assertEqual(value['category'],'validation')
    def test_wrong_peer_is_rejected_before_gate(self):
        gate=Mock();self.launch(gate,os.getuid()+1)
        self.assertIn(b'502',self.client.recv(1024));gate.open.assert_not_called()
    def test_unsafe_request_is_rejected_before_gate(self):
        gate=Mock();self.launch(gate);self.client.sendall(b'CONNECT localhost:5150 HTTP/1.1\r\nHost: localhost:5150\r\n\r\n')
        self.assertIn(b'502',self.client.recv(1024));gate.open.assert_not_called()
    def test_header_bound(self):
        gate=Mock();self.launch(gate);self.client.sendall(b'x'*transport.MAX_HEADER)
        self.assertIn(b'502',self.client.recv(1024));gate.open.assert_not_called()
    def test_pipeline_refused_before_gate(self):
        gate=Mock();self.launch(gate);self.client.sendall(b'GET http://login.example/ HTTP/1.1\r\nHost: login.example\r\n\r\nNEXT REQUEST')
        self.assertIn(b'502',self.client.recv(1024));gate.open.assert_not_called()
    def test_http_form_forwarded_once_with_response(self):
        upstream,peer=socket.socketpair();upstream.settimeout(2);peer.settimeout(2);self.addCleanup(peer.close)
        gate=Mock();gate.open.return_value=upstream;thread=self.launch(gate)
        self.client.sendall(b'POST http://login.example/form HTTP/1.1\r\nHost: login.example\r\nContent-Length: 3\r\n\r\nabc')
        data=b''
        while not data.endswith(b'abc'):data+=peer.recv(4096)
        self.assertTrue(data.startswith(b'POST /form HTTP/1.1'))
        peer.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK');peer.shutdown(socket.SHUT_WR)
        response=b''
        while True:
            chunk=self.client.recv(4096)
            if not chunk:break
            response+=chunk
        self.assertTrue(response.endswith(b'OK'));thread.join(2);self.assertFalse(thread.is_alive())
    def test_connect_keeps_tls_bytes_opaque_and_handles_half_close(self):
        upstream,peer=socket.socketpair();peer.settimeout(2);self.addCleanup(peer.close)
        gate=Mock();gate.open.return_value=upstream;thread=self.launch(gate)
        self.client.sendall(b'CONNECT login.example:443 HTTP/1.1\r\nHost: login.example:443\r\n\r\n')
        self.assertIn(b'200',self.client.recv(1024))
        self.client.sendall(b'OPAQUE PUBLIC TLS FIXTURE');self.client.shutdown(socket.SHUT_WR)
        self.assertEqual(peer.recv(1024),b'OPAQUE PUBLIC TLS FIXTURE');self.assertEqual(peer.recv(1),b'')
        peer.sendall(b'OPAQUE REPLY');peer.shutdown(socket.SHUT_WR)
        self.assertEqual(self.client.recv(1024),b'OPAQUE REPLY');thread.join(2);self.assertFalse(thread.is_alive())
    def test_session_ends_without_waiting_for_remote_eof(self):
        left,right=socket.socketpair();self.addCleanup(left.close);self.addCleanup(right.close)
        limits=transport.TransportLimits(deadline=time.monotonic()+0.1,selected=lambda:True)
        start=time.monotonic()
        with self.assertRaisesRegex(ValueError,'session-ended'):transport.relay(self.server,left,limits)
        self.assertLess(time.monotonic()-start,1)
    def test_byte_limit(self):
        limits=transport.TransportLimits(deadline=time.monotonic()+1,selected=lambda:True,max_bytes=3)
        with self.assertRaisesRegex(ValueError,'byte-limit'):limits.account(4)
    def test_network_change_ends_transport(self):
        limits=transport.TransportLimits(deadline=time.monotonic()+1,selected=lambda:False)
        with self.assertRaisesRegex(ValueError,'session-ended'):limits.check()
    def test_rejected_tls_reset_closes_bridge_without_traceback(self):
        with patch.object(transport.socket,'socket') as factory,patch.object(transport,'relay',side_effect=ConnectionResetError):
            transport.bridge_connection(self.server,'PUBLIC-FIXTURE-SOCKET',self.limits)
            factory.return_value.close.assert_called_once();self.assertEqual(self.server.fileno(),-1)

if __name__=='__main__':unittest.main()
