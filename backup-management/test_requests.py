import json
import os
from pathlib import Path
import tempfile
import unittest
from button_request import consume,validate


class RequestTests(unittest.TestCase):
    def test_only_literal_fresh_current_boot_requests(self):
        good={'action':'backup','boot':'current','created':100,'nonce':'a'*32}
        self.assertEqual(validate(good,'current',101),'backup')
        for value,boot,now in [({**good,'action':'mount /dev/sda1'},'current',101),
                (good,'other',101),(good,'current',116),({**good,'created':True},'current',1),
                ({**good,'command':'anything'},'current',101),({**good,'nonce':'../escape'},'current',101)]:
            with self.assertRaises(ValueError):validate(value,boot,now)

    @unittest.skipUnless(hasattr(os,'getuid'),'Linux file metadata')
    def test_consume_expired_and_invalid_requests_without_worker_entry(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);control=root/'control';control.mkdir(mode=0o700)
            runtime=root/'runtime';runtime.mkdir(mode=0o700)
            request=control/'request';entry=runtime/'entry.json'
            for raw,age in [(b'backup\n',40),(b'restore /tmp/private\n',0),(b'backup',0)]:
                request.write_bytes(raw);request.chmod(0o600);os.utime(request,(100-age,100-age))
                with self.assertRaises(ValueError):consume(request,entry,owner=os.getuid(),clock=lambda:100)
                # Oversized input may be retained for review; never publish entry.
                self.assertFalse(entry.exists())
                request.unlink(missing_ok=True)
            request.write_bytes(b'backup\n');request.chmod(0o600);os.utime(request,(100,100))
            value=consume(request,entry,owner=os.getuid(),clock=lambda:100,monotonic=lambda:5,boot=lambda:'current')
            self.assertFalse(request.exists());self.assertEqual(json.loads(entry.read_text()),value)
            self.assertEqual(entry.stat().st_mode&0o777,0o600)


if __name__=='__main__':unittest.main()
