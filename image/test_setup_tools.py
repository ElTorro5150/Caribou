import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import create_setup
import setup_intake
import test_bootstrap_config as fixtures


class SetupCreator(unittest.TestCase):
    def test_hash_secret_only_in_stdin_and_strong_parameters(self):
        secret = 'synthetic-test-password-only'
        good = fixtures.PrivateSetupValidation().fixture()['adminPasswordHash']
        with patch.object(create_setup.subprocess, 'run', return_value=subprocess.CompletedProcess([],0,good.encode())) as call:
            self.assertEqual(create_setup.hash_password(secret), good)
        args, kwargs = call.call_args
        self.assertNotIn(secret, ' '.join(args[0]))
        self.assertEqual(kwargs['input'], (secret+'\n').encode())
        self.assertTrue(args[0][4].startswith('rounds=200000$'))
        self.assertEqual(kwargs['stderr'], subprocess.DEVNULL)

    def test_weak_or_multiline_password_refused(self):
        with patch.object(create_setup.subprocess, 'run') as call:
            for value in ('short', 'synthetic\npassword-long', 'x'*257):
                with self.assertRaises(ValueError): create_setup.hash_password(value)
            call.assert_not_called()

    def test_unsupported_openssl_hash_refused(self):
        with patch.object(create_setup.subprocess, 'run', return_value=subprocess.CompletedProcess([],0,b'$6$weak$hash')):
            with self.assertRaisesRegex(ValueError,'strong-hash-not-supported'):
                create_setup.hash_password('synthetic-long-password')

    def test_creator_validates_drops_comments_and_refuses_overwrite(self):
        value = fixtures.PrivateSetupValidation().fixture()
        with patch.object(create_setup,'hash_password',return_value=value['adminPasswordHash']):
            raw = create_setup.encode_setup(value['hostname'], value['sshPublicKey'], 'synthetic-only', value['wifi']['ssid'], value['wifi']['passphrase'])
        self.assertNotIn(b'owner@example',raw)
        with tempfile.TemporaryDirectory() as directory:
            path = create_setup.write_new(directory,raw)
            self.assertEqual(path.read_bytes(),raw)
            with self.assertRaises(FileExistsError): create_setup.write_new(directory,raw)
            self.assertEqual(path.read_bytes(),raw)


@unittest.skipUnless(os.name == 'posix','Linux descriptor reader')
class SetupIntake(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.raw = json.dumps(fixtures.PrivateSetupValidation().fixture()).encode()
        self.path = self.directory/'steve-setup.json'
        self.path.write_bytes(self.raw)

    def readonly(self):
        return patch.object(setup_intake.os,'fstatvfs',return_value=types.SimpleNamespace(f_flag=os.ST_RDONLY))

    def test_writable_media_refused(self):
        with self.assertRaisesRegex(ValueError,'read-only'): setup_intake.read_setup(self.directory)

    def test_bounded_valid_read(self):
        with self.readonly(): self.assertEqual(setup_intake.read_setup(self.directory),self.raw)

    def test_symlink_hardlink_oversize_and_fifo_refused(self):
        original = self.directory/'original'
        self.path.rename(original)
        self.path.symlink_to(original)
        with self.readonly(), self.assertRaises(OSError): setup_intake.read_setup(self.directory)
        self.path.unlink()
        os.link(original,self.path)
        with self.readonly(), self.assertRaises(ValueError): setup_intake.read_setup(self.directory)
        self.path.unlink()
        self.path.write_bytes(b'x'*8193)
        with self.readonly(), self.assertRaises(ValueError): setup_intake.read_setup(self.directory)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.readonly(), self.assertRaises(ValueError): setup_intake.read_setup(self.directory)


if __name__ == '__main__': unittest.main()
