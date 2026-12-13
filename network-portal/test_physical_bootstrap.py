import base64,hashlib,os,tempfile,unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import physical_bootstrap as bootstrap

@unittest.skipUnless(os.name=='posix' and os.geteuid()==0,'root regular-file bootstrap tests')
class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir='/root');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.values={name:b'# synthetic public source\n' for name in bootstrap.EXPECTED}
        self.stack.enter_context(patch.object(bootstrap,'INPUT',self.root))
        self.stack.enter_context(patch.object(bootstrap,'PAYLOAD',{n:base64.b64encode(v).decode() for n,v in self.values.items()}))
        self.stack.enter_context(patch.object(bootstrap,'INVENTORY',{n:hashlib.sha256(v).hexdigest() for n,v in self.values.items()}))
    def test_exact_fresh_source_and_no_overwrite(self):
        folder=bootstrap.stage();bootstrap.validate(folder)
        with self.assertRaises(FileExistsError):bootstrap.stage()
    def test_bad_digest_refused_before_source_creation(self):
        bootstrap.INVENTORY['display_exec.py']='0'*64
        with self.assertRaises(ValueError):bootstrap.stage()
        self.assertFalse((self.root/'code').exists())
    def test_recovery_refuses_changed_source(self):
        folder=bootstrap.stage();(folder/'display_exec.py').write_text('# changed')
        with self.assertRaises(ValueError):bootstrap.validate(folder)
    def test_recovery_refuses_symlink_and_extra_file(self):
        folder=bootstrap.stage();(folder/'extra.py').write_text('# extra')
        with self.assertRaises(ValueError):bootstrap.validate(folder)
        (folder/'extra.py').unlink();(folder/'display_exec.py').unlink();(folder/'display_exec.py').symlink_to('/etc/passwd')
        with self.assertRaises(OSError):bootstrap.validate(folder)
    def test_unsafe_parent_refused(self):
        self.root.chmod(0o777)
        with self.assertRaises(ValueError):bootstrap.stage()
