import hashlib
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from types import SimpleNamespace

from steve5150 import system_control as control
from steve5150.tests import test_app as app_tests


class CapabilityTests(unittest.TestCase):
    def test_missing_untrusted_or_modified_helper_stays_disabled(self):
        with tempfile.TemporaryDirectory() as td:
            helper, marker, broker = Path(td)/"helper.py", Path(td)/"marker.json", Path(td)/"broker.py"
            helper.write_bytes(b"reviewed helper");broker.write_bytes(b"reviewed broker")
            digest=hashlib.sha256(helper.read_bytes()).hexdigest();bridge=hashlib.sha256(broker.read_bytes()).hexdigest()
            marker.write_text(json.dumps({"version":3,"transport":"unix-socket","helperSha256":digest,"brokerSha256":bridge}))
            sock=MagicMock();sock.is_socket.return_value=True;sock.stat.return_value=SimpleNamespace(st_uid=0)
            with patch.object(control,"HELPER",helper),patch.object(control,"MARKER",marker),patch.object(control,"BROKER",broker),patch.object(control,"HELPER_SHA256",digest),patch.object(control,"BROKER_SHA256",bridge),patch.object(control,"SOCKET",sock):
                with patch.object(control,"trusted_file",return_value=False):self.assertFalse(control.capabilities()["ready"])
                with patch.object(control,"trusted_file",return_value=True), patch.object(control,"probe",return_value=True):
                    self.assertTrue(control.capabilities()["ready"])
                    broker.write_bytes(b"modified")
                    self.assertFalse(control.capabilities()["ready"])

    def test_fixed_socket_request_and_failure_are_not_falsely_confirmed(self):
        with patch.object(control.socket,"AF_UNIX",1,create=True), patch.object(control.socket,"socket") as factory:
            connection=factory.return_value.__enter__.return_value
            connection.recv.return_value=b'{"ok":true,"action":"reboot"}\n'
            self.assertEqual(control.request_action("reboot")["result"],"requested")
            connection.connect.assert_called_with(str(control.SOCKET))
            sent=json.loads(connection.sendall.call_args.args[0]);self.assertEqual(sent,{"action":"reboot","confirmation":"Reboot"})
            for raw in [b'',b'{"ok":true,"action":"shutdown"}\n',b'bad\n']:
                connection.recv.return_value=raw
                self.assertFalse(control.request_action("reboot")["ok"])
            connection.connect.side_effect=socket.timeout()
            self.assertFalse(control.request_action("reboot")["ok"])
        with patch.object(control.socket,"AF_UNIX",1,create=True), patch.object(control.socket,"socket") as factory:
            with self.assertRaises(ValueError):control.request_action("/bin/sh")
            factory.assert_not_called()


class SystemApiTests(unittest.TestCase):
    setUp = app_tests.Steve5150AppTests.setUp
    tearDown = app_tests.Steve5150AppTests.tearDown
    authenticate_test_client = app_tests.Steve5150AppTests.authenticate_test_client
    origin_headers = app_tests.Steve5150AppTests.origin_headers

    def test_photo_subpage_has_navigation_but_no_unprotected_photo_data(self):
        response=self.client.get("/photos")
        self.assertEqual(response.status_code,200)
        self.assertIn('href="/"',response.get_data(as_text=True))
        self.assertEqual(self.client.get("/api/photos").status_code,401)

    def test_auth_origin_confirmation_and_installation_are_required(self):
        body={"action":"reboot","confirmation":"Reboot"}
        with patch("steve5150.app.system_control.request_action") as run:
            self.assertEqual(self.client.get("/api/system-control").status_code,401)
            self.assertEqual(self.client.post("/api/system-control",headers=self.origin_headers(),json=body).status_code,401)
            self.authenticate_test_client()
            self.assertEqual(self.client.post("/api/system-control",headers={"Origin":"https://evil.example"},json=body).status_code,403)
            for payload in [[],{}, {"action":["reboot"]}, {"action":"shell"}, {"action":"reboot","confirmation":"yes"}]:
                self.assertEqual(self.client.post("/api/system-control",headers=self.origin_headers(),json=payload).status_code,400)
            with patch("steve5150.app.system_control.capabilities",return_value={"ready":False,"actions":[]}):
                self.assertEqual(self.client.post("/api/system-control",headers=self.origin_headers(),json=body).status_code,503)
            run.assert_not_called()

    def test_confirmed_actions_are_audited_and_cooldown_is_reported(self):
        self.authenticate_test_client()
        with patch("steve5150.app.system_control.capabilities",return_value={"ready":True,"actions":list(control.CONFIRMATIONS)}):
            for action in control.CONFIRMATIONS:
                with patch("steve5150.app.system_control.request_action",return_value={"ok":True,"action":action}) as run:
                    response=self.client.post("/api/system-control",headers=self.origin_headers(),json={"action":action,"confirmation":control.CONFIRMATIONS[action]})
                    self.assertEqual(response.status_code,200 if action=="restart-frameos" else 202)
                    run.assert_called_once_with(action)
            with patch("steve5150.app.system_control.request_action",return_value={"ok":False,"error":"cooldown","retryAfter":60}):
                self.assertEqual(self.client.post("/api/system-control",headers=self.origin_headers(),json={"action":"reboot","confirmation":"Reboot"}).status_code,429)
        from steve5150 import db
        with db.connect(self.db_path) as connection:
            rows=connection.execute("SELECT result FROM audit WHERE event='system_control'").fetchall()
        self.assertEqual(sum(row[0]=="requested" for row in rows),5)
        self.assertEqual(sum(row[0]=="success" for row in rows),4)

    def test_audit_failure_prevents_execution(self):
        self.authenticate_test_client()
        import sqlite3
        with patch("steve5150.app.system_control.capabilities",return_value={"ready":True,"actions":list(control.CONFIRMATIONS)}), patch("steve5150.app.state.write_audit",side_effect=sqlite3.OperationalError()), patch("steve5150.app.system_control.request_action") as run:
            response=self.client.post("/api/system-control",headers=self.origin_headers(),json={"action":"shutdown","confirmation":"Shut Down"})
        self.assertEqual(response.status_code,503)
        run.assert_not_called()
