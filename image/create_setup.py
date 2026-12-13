"""Interactive private USB setup creator. Never run against a release tree.

Requires Python 3 and OpenSSL with SHA512-crypt support. Passwords travel to
OpenSSL through stdin, never process arguments. This does not enroll a frame.
"""
import argparse
import getpass
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
from bootstrap_config import parse, password_hash


def hash_password(password, executable='openssl'):
    if not isinstance(password, str) or len(password) < 14 or len(password.encode()) > 256:
        raise ValueError('administrator-password-needs-14-to-256-characters')
    if any(ord(c) < 32 or ord(c) == 127 for c in password):
        raise ValueError('password-control-character-refused')
    salt = ''.join(secrets.choice('./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz') for _ in range(16))
    result = subprocess.run(
        [executable, 'passwd', '-6', '-salt', 'rounds=200000$'+salt, '-stdin'],
        input=(password+'\n').encode(), stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=30, check=False)
    if result.returncode:
        raise ValueError('openssl-password-hashing-failed')
    try:
        return password_hash(result.stdout.decode('ascii').strip())
    except (ValueError, UnicodeError):
        raise ValueError('openssl-strong-hash-not-supported') from None


def encode_setup(hostname, public_key, password, ssid, phrase, hidden=False, executable='openssl'):
    value = {'schema':1, 'hostname':hostname, 'sshPublicKey':public_key,
             'adminPasswordHash':hash_password(password, executable),
             'wifi':{'ssid':ssid, 'passphrase':phrase, 'hidden':hidden}}
    raw = (json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode()
    validated = parse(raw)
    value['sshPublicKey'] = validated.ssh_public_key
    return (json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode()


def write_new(directory, raw):
    parse(raw)
    path = Path(directory).resolve(strict=True)
    if not path.is_dir():
        raise ValueError('existing-usb-directory-required')
    # Exclusive creation refuses existing files/symlinks and never overwrites.
    target = path/'steve-setup.json'
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def main():
    parser = argparse.ArgumentParser(description='Create private first-boot input on your setup USB. Do not upload this file.')
    parser.add_argument('--usb-directory', required=True)
    parser.add_argument('--public-key', required=True, help='Ed25519 .pub file, never a private key')
    parser.add_argument('--openssl', default='openssl', help='Trusted local OpenSSL executable')
    args = parser.parse_args()
    if not shutil.which(args.openssl):
        raise ValueError('trusted-openssl-required-on-this-computer')
    with Path(args.public_key).open('rb') as source:
        key = source.read(1025)
    if len(key) > 1024:
        raise ValueError('public-key-file-too-large')
    host = input('Frame name (for example family-frame): ').strip()
    ssid = input('Wi-Fi network name: ')
    phrase = getpass.getpass('Wi-Fi password (hidden): ')
    hidden = input('Hidden Wi-Fi network? [y/N]: ').lower() == 'y'
    password = getpass.getpass('New frame administrator password (14+ characters): ')
    if password != getpass.getpass('Confirm administrator password: '):
        raise ValueError('password-confirmation-does-not-match')
    raw = encode_setup(host, key.decode('utf-8').strip(), password, ssid, phrase, hidden, args.openssl)
    write_new(args.usb_directory, raw)
    print('Created steve-setup.json. Keep this USB private: it contains your Wi-Fi password.')
    print('FAT/exFAT does not enforce private file permissions. Remove the USB after provisioning; erase it securely when no longer needed.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError, UnicodeError):
        raise SystemExit('Setup file not created or incomplete; check inputs, destination and trusted OpenSSL. No secret values displayed.') from None
