"""Bounded private identity format. No media discovery or service activation.

Only synthetic bundles belong in tests. Real bundles contain private keys and
must never enter source control, builders, logs or release assets.
"""
import ast
import base64
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import tempfile

from bootstrap_config import public_key, unique_object
from firstboot_files import Files, record

MAX_BUNDLE = 131072
MAX_CREDENTIALS = 128
CA_BASE = 'srv/frameos/state/steve5150/caddy-data/caddy/pki/authorities/local/'
DB_PATH = 'srv/frameos/state/steve5150/app/steve5150.sqlite3'
PENDING = 'srv/frameos/state/steve5150/caddy-data/.steve-identity-clock-pending'
SSH_PRIVATE = 'etc/ssh/ssh_host_ed25519_key'
SSH_PUBLIC = SSH_PRIVATE+'.pub'
KEY_PATHS = (SSH_PRIVATE, SSH_PUBLIC, *(CA_BASE+n for n in
             ('root.crt', 'root.key', 'intermediate.crt', 'intermediate.key')))
COLUMNS = ('credential_id', 'public_key', 'sign_count', 'transports_json',
           'device_name', 'aaguid', 'backed_up', 'created_at', 'last_used_at', 'revoked_at')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def decode(value, limit=16384):
    if not isinstance(value, str) or len(value) > limit*2:
        raise ValueError('invalid-identity-value')
    try:
        data = base64.b64decode(value, validate=True)
    except ValueError:
        raise ValueError('invalid-identity-value') from None
    if not 1 <= len(data) <= limit:
        raise ValueError('invalid-identity-value')
    return data


def selection(value):
    if not isinstance(value, dict) or set(value) != {'bundleSha256', 'caSha256', 'sshPublicKey'}:
        raise ValueError('invalid-identity-selection')
    for name in ('bundleSha256', 'caSha256'):
        if not isinstance(value[name], str) or not re.fullmatch('[0-9a-f]{64}', value[name]):
            raise ValueError('invalid-identity-selection')
    if public_key(value['sshPublicKey']) != value['sshPublicKey']:
        raise ValueError('canonical-recovery-host-key-required')
    return dict(value)


def credential(row):
    if not isinstance(row, dict) or set(row) != set(COLUMNS):
        raise ValueError('invalid-recovered-credential')
    row = dict(row)
    value = row['credential_id']
    if not isinstance(value, str) or not re.fullmatch('[A-Za-z0-9_-]{1,2048}', value):
        raise ValueError('invalid-recovered-credential')
    row['public_key'] = decode(row['public_key'], 4096)
    for name in ('sign_count', 'created_at', 'last_used_at', 'revoked_at'):
        value = row[name]
        if name in ('last_used_at', 'revoked_at') and value is None:
            continue
        if type(value) is not int or not 0 <= value < 2**63:
            raise ValueError('invalid-recovered-credential')
    if type(row['backed_up']) is not int or row['backed_up'] not in (0, 1):
        raise ValueError('invalid-recovered-credential')
    name = row['device_name']
    if not isinstance(name, str) or not 1 <= len(name.encode('utf-8')) <= 256 or any(ord(c)<32 or ord(c)==127 for c in name):
        raise ValueError('invalid-recovered-credential')
    guid = row['aaguid']
    if guid is not None and (not isinstance(guid, str) or not re.fullmatch('[0-9a-fA-F-]{36}', guid)):
        raise ValueError('invalid-recovered-credential')
    try:
        transports = json.loads(row['transports_json'])
    except (TypeError, ValueError):
        raise ValueError('invalid-recovered-credential') from None
    allowed = {'usb', 'nfc', 'ble', 'internal', 'hybrid', 'smart-card'}
    if not isinstance(transports, list) or len(transports)>6 or any(not isinstance(t,str) or t not in allowed for t in transports) or len(set(transports)) != len(transports):
        raise ValueError('invalid-recovered-credential')
    row['transports_json'] = json.dumps(transports, separators=(',', ':'))
    return row


def run(args, input=None):
    result = subprocess.run(args, input=input, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=20)
    if result.returncode or len(result.stdout)>65536:
        raise ValueError('identity-cryptographic-check-failed')
    return result.stdout


def verify_keys(files, expected):
    """Verify CA chain/key pairs and host key; dates wait for NTP at first boot.

    Chain validation deliberately excludes date checks here: the appliance's
    RTC can be wrong before networking is admitted. Caddy's recovery marker
    requires synchronization before issuing a new leaf certificate.
    """
    with tempfile.TemporaryDirectory(prefix='steve-identity-verify-') as name:
        directory = Path(name)
        for index, path in enumerate(KEY_PATHS):
            target = directory/str(index)
            target.write_bytes(files[path]); target.chmod(0o600)
        ssh = run(['/usr/bin/ssh-keygen', '-y', '-f', str(directory/'0')]).decode().strip()
        if public_key(ssh) != public_key(files[SSH_PUBLIC].decode().removesuffix('\n')) or public_key(ssh) != expected['sshPublicKey']:
            raise ValueError('recovered-host-key-mismatch')
        if digest(files[CA_BASE+'root.crt']) != expected['caSha256']:
            raise ValueError('recovered-ca-mismatch')
        for cert_index, key_index in (('2','3'), ('4','5')):
            certificate = directory/cert_index
            text = run(['/usr/bin/openssl', 'x509', '-in', str(certificate), '-noout', '-ext', 'basicConstraints']).decode()
            if 'CA:TRUE' not in text:
                raise ValueError('recovered-ca-constraint-required')
            cert_public = run(['/usr/bin/openssl', 'x509', '-in', str(certificate), '-pubkey', '-noout'])
            cert_der = run(['/usr/bin/openssl', 'pkey', '-pubin', '-outform', 'DER'], cert_public)
            key_der = run(['/usr/bin/openssl', 'pkey', '-in', str(directory/key_index), '-pubout', '-outform', 'DER'])
            if cert_der != key_der:
                raise ValueError('recovered-ca-key-mismatch')
        run(['/usr/bin/openssl', 'verify', '-no_check_time', '-check_ss_sig',
             '-CAfile', str(directory/'2'), str(directory/'2'), str(directory/'4')])


def inspect_bundle(raw, expected, hostname):
    """Bounded format/hash inspection for portable owner-media preparation.

    This is not cryptographic key validation. First-boot admission must call
    parse_bundle, which additionally invokes the actual Linux crypto tools.
    """
    expected = selection(expected)
    if not isinstance(raw, bytes) or not 1 <= len(raw) <= MAX_BUNDLE or digest(raw) != expected['bundleSha256']:
        raise ValueError('identity-bundle-integrity-failed')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
    except (UnicodeError, ValueError):
        raise ValueError('invalid-identity-bundle') from None
    if not isinstance(value, dict) or set(value) != {'schema', 'hostname', 'origin', 'files', 'credentials'} or type(value['schema']) is not int or value['schema'] != 1:
        raise ValueError('invalid-identity-bundle')
    if value['hostname'] != hostname or value['origin'] != 'https://'+hostname+'.local:5150':
        raise ValueError('identity-origin-mismatch')
    if not isinstance(value['files'], dict) or set(value['files']) != set(KEY_PATHS):
        raise ValueError('identity-inventory-mismatch')
    files = {path:decode(data) for path,data in value['files'].items()}
    if digest(files[CA_BASE+'root.crt']) != expected['caSha256']:
        raise ValueError('recovered-ca-mismatch')
    if public_key(files[SSH_PUBLIC].decode().removesuffix('\n')) != expected['sshPublicKey']:
        raise ValueError('recovered-host-key-mismatch')
    rows = value['credentials']
    if not isinstance(rows, list) or len(rows)>MAX_CREDENTIALS:
        raise ValueError('identity-credential-limit')
    rows = [credential(row) for row in rows]
    if len({r['credential_id'] for r in rows}) != len(rows):
        raise ValueError('duplicate-recovered-credential')
    return files, rows


def parse_bundle(raw, expected, hostname):
    files, rows = inspect_bundle(raw, expected, hostname)
    verify_keys(files, selection(expected))
    return files, rows


def database_bytes(root, rows):
    # Extract only a literal schema from the manifest-verified installed module;
    # do not execute a restored database schema or arbitrary Python module.
    tree = Files(root)
    try:
        value = tree.read('srv/frameos/steve5150/app/steve5150/db.py')
    finally:
        tree.close()
    if value is None or value['uid'] != 0 or value['mode'] & 0o022:
        raise ValueError('trusted-credential-schema-required')
    source = ast.parse(base64.b64decode(value['data']))
    schemas = [ast.literal_eval(node.value) for node in source.body if isinstance(node, ast.Assign)
               and any(isinstance(target, ast.Name) and target.id=='SCHEMA' for target in node.targets)]
    if len(schemas)!=1 or not isinstance(schemas[0],str):
        raise ValueError('trusted-credential-schema-required')
    with tempfile.TemporaryDirectory(prefix='steve-identity-db-') as name:
        path = Path(name)/'credentials.sqlite3'
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(schemas[0])
            actual = tuple(row[1] for row in db.execute('PRAGMA table_info(credentials)'))
            if actual != COLUMNS:
                raise ValueError('unsupported-credential-schema')
            db.executemany('INSERT INTO credentials('+','.join(COLUMNS)+') VALUES('+','.join('?' for _ in COLUMNS)+')',
                           [tuple(row[column] for column in COLUMNS) for row in rows])
            for table in ('sessions','auth_flows','pairing','audit'):
                if db.execute('SELECT count(*) FROM '+table).fetchone()[0] != 0:
                    raise ValueError('recovered-transient-access-refused')
        data = path.read_bytes()
        if len(data)>262144:
            raise ValueError('recovered-database-too-large')
        return data


def recovered_plan(root, raw, expected, hostname):
    files, rows = parse_bundle(raw, expected, hostname)
    plan = {path:record(data, mode=0o644 if path==SSH_PUBLIC else 0o600,
                      uid=0 if path.startswith('etc/') else 1000,
                      gid=0 if path.startswith('etc/') else 1000) for path,data in files.items()}
    plan[DB_PATH] = record(database_bytes(root, rows), uid=1000, gid=1000)
    plan[PENDING] = record(b'recovered-ca-awaiting-synchronized-clock\n', uid=1000, gid=1000)
    return plan


def prepare_destinations(tree):
    """Create only fixed empty private CA directories, before the file journal.

    Failure can leave empty directories, never partially admitted identities.
    All populated identity files still belong to the replayable transaction.
    """
    directory, unused = tree.parent(PENDING)
    try:
        info = os.fstat(directory)
        if info.st_uid != 1000 or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('private-caddy-state-directory-required')
        for part in ('caddy','pki','authorities','local'):
            created = False
            try:
                os.mkdir(part, mode=0o700, dir_fd=directory); created = True
            except FileExistsError:
                pass
            child = os.open(part, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW, dir_fd=directory)
            try:
                if created:
                    os.fchown(child,1000,1000); os.fchmod(child,0o700); os.fsync(child); os.fsync(directory)
                info = os.fstat(child)
                if info.st_uid != 1000 or info.st_gid != 1000 or stat.S_IMODE(info.st_mode) != 0o700:
                    raise ValueError('private-caddy-state-directory-required')
            except BaseException:
                os.close(child); raise
            os.close(directory); directory = child
    finally:
        os.close(directory)


def make_bundle(hostname, files, rows):
    """Pure serialization for a separately authorized, quiesced private export."""
    if not re.fullmatch('[a-z](?:[a-z0-9-]{0,30}[a-z0-9])?', hostname) or set(files)!=set(KEY_PATHS):
        raise ValueError('invalid-export-identity')
    value = {'schema':1, 'hostname':hostname, 'origin':'https://'+hostname+'.local:5150',
             'files':{path:base64.b64encode(data).decode() for path,data in files.items()},
             'credentials':rows}
    raw = (json.dumps(value, separators=(',', ':'), sort_keys=True)+'\n').encode()
    expected = {'bundleSha256':digest(raw), 'caSha256':digest(files[CA_BASE+'root.crt']),
                'sshPublicKey':public_key(files[SSH_PUBLIC].decode().removesuffix('\n'))}
    parse_bundle(raw, expected, hostname)
    return raw, expected
