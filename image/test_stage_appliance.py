import os
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).parent))
from stage_appliance import normalize_app_source


@unittest.skipUnless(os.name=='posix' and getattr(os,'geteuid',lambda:-1)()==0,'Root metadata normalization test')
class CodeOwnership(unittest.TestCase):
    def test_archive_write_bits_removed_without_content_change(self):
        with tempfile.TemporaryDirectory() as directory:
            app=Path(directory)/'srv/frameos/steve5150/app';app.mkdir(parents=True)
            app.chmod(0o775)
            p=app/'synthetic.py';p.write_bytes(b'public synthetic code');p.chmod(0o664)
            self.assertEqual(normalize_app_source(directory),2)
            self.assertEqual(p.read_bytes(),b'public synthetic code')
            self.assertEqual(app.stat().st_mode&0o777,0o755)
            self.assertEqual(p.stat().st_mode&0o777,0o644)

    def test_symlink_refused_before_mutating_other_files(self):
        with tempfile.TemporaryDirectory() as directory:
            app=Path(directory)/'srv/frameos/steve5150/app';app.mkdir(parents=True)
            p=app/'synthetic.py';p.write_bytes(b'public');p.chmod(0o664)
            (app/'unsafe').symlink_to(p)
            with self.assertRaises(ValueError):normalize_app_source(directory)
            self.assertEqual(p.stat().st_mode&0o777,0o664)


if __name__=='__main__':unittest.main()
