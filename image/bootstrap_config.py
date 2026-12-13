"""Strict private maintainer input for fresh images; no device/file mutations.

Input is supplied separately after flashing. Never include a filled setup file in
an image or repository. The recipient receives the already-provisioned appliance.
"""
import base64
from dataclasses import dataclass, field
import json
import re
import struct
import uuid

MAX_INPUT_BYTES = 8192

@dataclass(frozen=True)
class Wifi:
    ssid: str = field(repr=False)
    passphrase: str = field(repr=False)
    hidden: bool = False

@dataclass(frozen=True)
class Setup:
    hostname: str
    ssh_public_key: str = field(repr=False)
    admin_password_hash: str = field(repr=False)
    wifi: Wifi = field(repr=False)
    identity_recovery: dict | None = field(default=None, repr=False)

def text(value, low, high):
    if not isinstance(value, str) or not low <= len(value.encode('utf-8')) <= high:
        raise ValueError('invalid-text-length')
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError('control-character-refused')
    return value

def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate-field-refused')
        result[key] = value
    return result

def public_key(value):
    parts = text(value, 1, 1024).split()
    if len(parts) < 2 or parts[0] != 'ssh-ed25519':
        raise ValueError('ed25519-key-required')
    try:
        wire = base64.b64decode(parts[1], validate=True)
    except (ValueError, TypeError):
        raise ValueError('invalid-public-key') from None
    tag = b'ssh-ed25519'
    if len(wire) != 4+len(tag)+4+32 or wire[:4+len(tag)] != struct.pack('>I', len(tag))+tag or wire[4+len(tag):8+len(tag)] != struct.pack('>I',32):
        raise ValueError('invalid-public-key')
    # Drop optional owner/account comments; no authorized_keys options accepted.
    return parts[0] + ' ' + parts[1]

def password_hash(value):
    value = text(value, 1, 256)
    match = re.fullmatch(r'\$6\$rounds=([0-9]{6,7})\$[./0-9A-Za-z]{8,16}\$[./0-9A-Za-z]{86}', value)
    if not match or not 100000 <= int(match[1]) <= 1000000:
        raise ValueError('strong-sha512-crypt-hash-required')
    return value

def parse(raw):
    if not isinstance(raw, bytes) or not 1 <= len(raw) <= MAX_INPUT_BYTES:
        raise ValueError('invalid-input-size')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError('invalid-setup-json') from None
    required = {'schema','hostname','sshPublicKey','adminPasswordHash','wifi'}
    if not isinstance(value, dict) or not required <= set(value) or set(value)-required-{'identityRecovery'} or type(value['schema']) is not int or value['schema'] != 1:
        raise ValueError('invalid-setup-schema')
    host = text(value['hostname'], 1, 32)
    if not re.fullmatch('[a-z](?:[a-z0-9-]{0,30}[a-z0-9])?', host):
        raise ValueError('invalid-hostname')
    wireless = value['wifi']
    if not isinstance(wireless, dict) or set(wireless) != {'ssid','passphrase','hidden'} or type(wireless['hidden']) is not bool:
        raise ValueError('invalid-wifi-schema')
    ssid = text(wireless['ssid'], 1, 32)
    phrase = text(wireless['passphrase'], 8, 64)
    if len(phrase.encode('utf-8')) == 64 and not re.fullmatch('[0-9a-fA-F]{64}', phrase):
        raise ValueError('invalid-wifi-passphrase')
    recovery = None
    if 'identityRecovery' in value:
        from identity_recovery import selection
        recovery = selection(value['identityRecovery'])
    return Setup(host, public_key(value['sshPublicKey']), password_hash(value['adminPasswordHash']), Wifi(ssid, phrase, wireless['hidden']), recovery)

def keyfile(setup, connection_uuid):
    identity = str(uuid.UUID(connection_uuid))
    # NM's documented decimal-byte SSID representation avoids ambiguous text
    # values and preserves UTF-8 bytes even for numeric/semicolon SSIDs.
    ssid = ''.join(str(byte)+';' for byte in setup.wifi.ssid.encode('utf-8'))
    phrase = setup.wifi.passphrase.replace('\\','\\\\').replace(' ','\\s')
    return ('[connection]\nid=Steve Wi-Fi\nuuid='+identity+'\ntype=wifi\nautoconnect=true\n'
            '[wifi]\nmode=infrastructure\nssid='+ssid+'\nhidden='+str(setup.wifi.hidden).lower()+'\n'
            '[wifi-security]\nkey-mgmt=wpa-psk\npsk='+phrase+'\n'
            '[ipv4]\nmethod=auto\n[ipv6]\nmethod=auto\n')
