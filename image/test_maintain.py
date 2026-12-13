import os
from pathlib import Path
import stat
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).parent))
import maintain


@unittest.skipUnless(os.name=='posix','Linux no-follow private config')
class MaintainerConfig(unittest.TestCase):
    def test_explicit_app_database_and_origin_without_shell_evaluation(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'config.env'
            path.write_text('STEVE5150_DB='+maintain.DATABASE+'\nSTEVE5150_ORIGIN=https://family-frame.local:5150\n')
            info=types.SimpleNamespace(st_mode=stat.S_IFREG|0o600,st_nlink=1,st_uid=1000,st_size=path.stat().st_size)
            with patch.object(maintain.os,'fstat',return_value=info):
                self.assertEqual(maintain.read_config(path),'https://family-frame.local:5150')
                for origin in ('https://evil.example','https://frame.local:5150;command','$(command)'):
                    path.write_text('STEVE5150_DB='+maintain.DATABASE+'\nSTEVE5150_ORIGIN='+origin+'\n')
                    with self.assertRaises(ValueError):maintain.read_config(path)

    def test_world_readable_or_wrong_owner_config_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'config.env';path.write_text('synthetic')
            for owner,mode in ((0,0o600),(1000,0o644)):
                info=types.SimpleNamespace(st_mode=stat.S_IFREG|mode,st_nlink=1,st_uid=owner,st_size=9)
                with patch.object(maintain.os,'fstat',return_value=info),self.assertRaises(ValueError):maintain.read_config(path)


if __name__=='__main__':unittest.main()
