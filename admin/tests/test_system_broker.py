import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import unittest
from unittest.mock import Mock


@unittest.skipUnless(sys.platform.startswith("linux"), "Peer credentials verified on Linux")
class BrokerTests(unittest.TestCase):
    def setUp(self):
        spec=importlib.util.spec_from_file_location("broker",Path(__file__).parents[1]/"steve-system-broker.py")
        self.broker=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.broker)

    def exchange(self,request,uid=None,perform=None):
        perform=perform or Mock(return_value={"ok":True,"action":"reboot"})
        client,server=socket.socketpair()
        try:
            client.sendall(json.dumps(request).encode()+b"\n")
            self.broker.handle(server,os.getuid() if uid is None else uid,perform)
            return json.loads(client.recv(4096)),perform
        finally:
            client.close();server.close()

    def test_confirmed_whitelist_and_short_phrases(self):
        for action,phrase in self.broker.CONFIRMATIONS.items():
            result,perform=self.exchange({"action":action,"confirmation":phrase})
            self.assertTrue(result["ok"]);perform.assert_called_once_with(action)

    def test_bad_peer_unknown_action_extra_arguments_and_wrong_confirmation_never_execute(self):
        for request in [{"action":"shell","confirmation":"Reboot"},{"action":"reboot","confirmation":"yes"},{"action":"reboot","confirmation":"Reboot","command":"/bin/sh"},[],{"action":["reboot"],"confirmation":"Reboot"}]:
            result,perform=self.exchange(request);self.assertFalse(result["ok"]);perform.assert_not_called()
        result,perform=self.exchange({"action":"reboot","confirmation":"Reboot"},uid=os.getuid()+1)
        self.assertFalse(result["ok"]);perform.assert_not_called()

    def test_probe_never_executes_and_command_failure_is_not_confirmed(self):
        result,perform=self.exchange({"probe":True});self.assertTrue(result["probe"]);perform.assert_not_called()
        perform=Mock(side_effect=subprocess.CalledProcessError(1,"systemctl"))
        result,_=self.exchange({"action":"reboot","confirmation":"Reboot"},perform=perform)
        self.assertFalse(result["ok"])

    def test_client_transport_works_with_no_new_privileges(self):
        import tempfile
        import threading
        with tempfile.TemporaryDirectory() as td:
            path=str(Path(td)/"control.sock")
            perform=Mock(return_value={"ok":True,"action":"restart-frameos"})
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
                listener.bind(path);listener.listen(1);listener.settimeout(10)
                def serve():
                    connection,_=listener.accept()
                    with connection:self.broker.handle(connection,os.getuid(),perform)
                thread=threading.Thread(target=serve,daemon=True);thread.start()
                script="from pathlib import Path;from steve5150 import system_control as c;import json,ctypes;assert ctypes.CDLL(None).prctl(39,0,0,0,0)==1;c.SOCKET=Path("+repr(path)+");print(json.dumps(c.request_action('restart-frameos')))"
                result=subprocess.run(["/usr/bin/setpriv","--no-new-privs",sys.executable,"-c",script],capture_output=True,text=True,check=True,timeout=15)
                thread.join(10);self.assertFalse(thread.is_alive())
                self.assertTrue(json.loads(result.stdout)["ok"])
                perform.assert_called_once_with("restart-frameos")
