import os
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).parent))
from normalize_board_ownership import normalize


@unittest.skipUnless(os.name=='posix' and getattr(os,'geteuid',lambda:-1)()==0,'Root-only ownership test')
class BoardOwnership(unittest.TestCase):
    def fixture(self,directory):
        roots=[]
        for name in ('candidate','donor'):
            root=Path(directory)/name;p=root/'usr/bin/brightness';p.parent.mkdir(parents=True)
            p.write_bytes(b'synthetic public board executable');p.chmod(0o755);os.chown(p,1000,1000);roots.append(root)
        return roots

    def test_identical_bytes_required_and_root_metadata_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root,donor=self.fixture(directory)
            normalize(root,donor)
            p=root/'usr/bin/brightness'
            self.assertEqual(p.read_bytes(),(donor/'usr/bin/brightness').read_bytes())
            self.assertEqual((p.stat().st_uid,p.stat().st_gid,p.stat().st_mode&0o777),(0,0,0o755))
            self.assertEqual((donor/'usr/bin/brightness').stat().st_uid,1000)

    def test_changed_binary_refuses_without_ownership_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root,donor=self.fixture(directory);p=root/'usr/bin/brightness';p.write_bytes(b'changed')
            with self.assertRaises(ValueError):normalize(root,donor)
            self.assertEqual(p.stat().st_uid,1000)


if __name__=='__main__':unittest.main()
