import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import reset_client as client

class ClientTests(unittest.TestCase):
 def test_nonroot_cannot_submit_reset(self):
  with patch.object(client.os,'geteuid',return_value=1000),patch.object(client.subprocess,'run') as run:
   with self.assertRaises(PermissionError):client.request()
   run.assert_not_called()
 @unittest.skipUnless(os.getuid()==0,'root readiness files')
 def test_installation_must_finish_and_status_must_be_idle(self):
  with tempfile.TemporaryDirectory(dir='/run') as name:
   root=Path(name);marker=root/'installed';status=root/'status.json'
   status.write_bytes(b'{"capabilityVersion":1,"ready":true,"phase":"ready"}');status.chmod(0o644)
   with patch.object(client,'INSTALLED',marker),patch.object(client,'STATUS',status):
    self.assertFalse(client.ready());marker.write_bytes(b'local-network-recovery-v1\n');marker.chmod(0o600);self.assertTrue(client.ready())
    status.write_bytes(b'{"capabilityVersion":1,"ready":true,"phase":"restoring"}');self.assertFalse(client.ready())
    marker.chmod(0o644);self.assertFalse(client.ready())

if __name__=='__main__':unittest.main()
