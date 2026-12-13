import base64
import json
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parent))
import bootstrap_config as config

class PrivateSetupValidation(unittest.TestCase):
    def fixture(self):
        tag = b'ssh-ed25519'
        wire = struct.pack('>I',len(tag))+tag+struct.pack('>I',32)+bytes(range(32))
        return {'schema':1, 'hostname':'family-frame',
                'sshPublicKey':'ssh-ed25519 '+base64.b64encode(wire).decode()+' owner@example.invalid',
                'adminPasswordHash':'$6$rounds=200000$syntheticsalt$'+'A'*86,
                'wifi':{'ssid':'Synthetic Wi-Fi','passphrase':'synthetic-passphrase','hidden':False}}

    def parse(self, value):
        return config.parse(json.dumps(value).encode())

    def test_valid_setup_has_no_identity_comments_or_secret_repr(self):
        setup = self.parse(self.fixture())
        self.assertNotIn('@', setup.ssh_public_key)
        for secret in ('Synthetic Wi-Fi','synthetic-passphrase','$6$', 'ssh-ed25519'):
            self.assertNotIn(secret, repr(setup))

    def test_duplicate_fields_refused(self):
        with self.assertRaisesRegex(ValueError, 'duplicate-field-refused'):
            config.parse(b'{"schema":1,"schema":1}')

    def test_oversized_and_invalid_json_refused(self):
        for raw in (b'x'*8193,b'\xff',b'{'):
            with self.assertRaises(ValueError):
                config.parse(raw)

    def test_unknown_control_fields_refused(self):
        value = self.fixture()
        value['shellCommand'] = 'do-something'
        with self.assertRaisesRegex(ValueError, 'invalid-setup-schema'):
            self.parse(value)

    def test_hostname_injection_refused(self):
        for host in ('root\nother','-frame','frame-','frame.local','$(command)','frame;command'):
            value = self.fixture(); value['hostname'] = host
            with self.assertRaises(ValueError): self.parse(value)

    def test_key_options_and_malformed_wire_refused(self):
        for key in ('command="sh" '+self.fixture()['sshPublicKey'], 'ssh-ed25519 Zm9v', 'ssh-ed25519 $$$', 'ssh-rsa AAAA'):
            value = self.fixture(); value['sshPublicKey'] = key
            with self.assertRaises(ValueError): self.parse(value)

    def test_weak_or_dangerous_hash_refused(self):
        for hashed in ('!', '', '$6$salt$'+'A'*86, '$6$rounds=9999999$syntheticsalt$'+'A'*86):
            value = self.fixture(); value['adminPasswordHash'] = hashed
            with self.assertRaises(ValueError): self.parse(value)

    def test_wifi_boundaries_and_injection_refused(self):
        for field, value in (('ssid','x'*33),('ssid','one\n[two]'),('passphrase','short'),('passphrase','x'*64),('hidden','false')):
            setup = self.fixture(); setup['wifi'][field] = value
            with self.assertRaises(ValueError): self.parse(setup)

    def test_numeric_utf8_and_semicolon_ssid_serializes_as_bytes(self):
        value = self.fixture(); value['wifi']['ssid'] = '12; café'
        result = config.keyfile(self.parse(value), '06a53a3a-d4e4-4e90-8f11-fcb86288bb24')
        self.assertIn('ssid=49;50;59;32;99;97;102;195;169;',result)

    def test_psk_backslash_and_spaces_are_escaped(self):
        value = self.fixture(); value['wifi']['passphrase'] = ' a\\secret '
        result = config.keyfile(self.parse(value), '06a53a3a-d4e4-4e90-8f11-fcb86288bb24')
        self.assertIn('psk=\\sa\\\\secret\\s\n',result)

if __name__ == '__main__':
    unittest.main()
