"""Exercise real Unix peer credentials against synthetic controller effects."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

import broker
from test_broker import Controller,IO


@unittest.skipUnless(hasattr(os,'geteuid') and os.geteuid()==0,'isolated Linux root socket tests')
class SocketTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='steve-tailnet-socket-',dir='/run')
        self.addCleanup(self.temp.cleanup)
        base=Path(self.temp.name);base.chmod(0o755);self.socket=base/'control.sock'
        self.pid=os.fork()
        if self.pid==0:
            try:
                broker.SOCKET=self.socket
                io=IO();io.verify_code=lambda:None
                broker.LinuxIO=lambda:io
                class SyntheticController(Controller):
                    def perform(self,value):
                        if value.get('action')=='synthetic-timeout':
                            raise subprocess.TimeoutExpired(['synthetic'],1,output='private synthetic sign-in URL')
                        return super().perform(value)
                broker.Controller=lambda unused:SyntheticController()
                broker.main()
            finally:os._exit(0)
        self.addCleanup(self.stop)
        deadline=time.monotonic()+5
        while not self.socket.exists():
            if time.monotonic()>deadline:self.fail('synthetic broker did not start')
            time.sleep(0.01)

    def stop(self):
        try:os.kill(self.pid,signal.SIGTERM)
        except ProcessLookupError:pass
        os.waitpid(self.pid,0)

    def request(self,wire,uid=1000):
        program="import socket,sys;s=socket.socket(socket.AF_UNIX);s.settimeout(4);s.connect(sys.argv[1]);s.sendall(sys.argv[2].encode());print(s.recv(8192).decode());s.close()"
        result=subprocess.run([sys.executable,'-I','-B','-c',program,str(self.socket),wire],
                              user=uid,group=1000,extra_groups=[],capture_output=True,text=True,timeout=6)
        self.assertEqual(result.returncode,0,result.stderr)
        return json.loads(result.stdout)

    def test_sonic_peer_can_read_synthetic_public_status(self):
        self.assertEqual(self.request('{"probe":true}\n'),{'ok':True,'state':'paused'})
    def test_unrelated_uid_denied_even_with_socket_group(self):
        self.assertEqual(self.request('{"ownerStatus":true}\n',uid=1001),{'ok':False,'error':'remote_action_unavailable'})
    def test_duplicate_owner_scope_denied_on_wire(self):
        self.assertFalse(self.request('{"ownerStatus":true,"ownerStatus":false}\n')['ok'])
    def test_multiple_requests_in_one_packet_denied(self):
        self.assertFalse(self.request('{"probe":true}\n{"ownerStatus":true}\n')['ok'])
    def test_oversized_packet_denied(self):
        self.assertFalse(self.request('{"probe":"'+'x'*4096+'"}\n')['ok'])
    def test_timed_out_effect_does_not_leak_or_kill_control_service(self):
        self.assertEqual(self.request('{"action":"synthetic-timeout"}\n'),{'ok':False,'error':'remote_action_unavailable'})
        self.assertTrue(self.request('{"probe":true}\n')['ok'])


if __name__=='__main__':unittest.main()
