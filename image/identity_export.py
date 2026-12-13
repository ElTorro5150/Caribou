"""Owner-invoked private export. Never stop services or discover storage.

The caller must first quiesce the uploader and HTTPS proxy in a separately
reviewed operation. This module is not invoked on boot or by image assembly.
"""
import base64
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys

from firstboot_files import Files
from identity_recovery import (COLUMNS, CA_BASE, DB_PATH, KEY_PATHS, MAX_CREDENTIALS,
                               make_bundle, run)


def read_database(tree):
    parent, name = tree.parent(DB_PATH)
    try:
        info = os.fstat(parent)
        if info.st_uid != 1000 or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('private-credential-directory-required')
        for suffix in ('-wal','-journal'):
            try:
                other = os.stat(name+suffix,dir_fd=parent,follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(other.st_mode) or other.st_nlink!=1 or other.st_size:
                raise ValueError('quiesced-credential-database-required')
        fd = os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or before.st_uid!=1000 or stat.S_IMODE(before.st_mode)!=0o600 or not 1<=before.st_size<=32*1024*1024:
                raise ValueError('private-credential-database-required')
            data = bytearray()
            while len(data)<=32*1024*1024:
                chunk = os.read(fd,65536)
                if not chunk:break
                data.extend(chunk)
            after = os.fstat(fd)
            identity = lambda i:(i.st_dev,i.st_ino,i.st_size,i.st_mtime_ns,i.st_ctime_ns)
            if len(data)!=before.st_size or identity(before)!=identity(after):
                raise ValueError('credential-database-changed')
        finally:
            os.close(fd)
    finally:
        os.close(parent)
    db = sqlite3.connect(':memory:')
    try:
        db.deserialize(bytes(data))
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError('credential-database-check-failed')
        if tuple(row[1] for row in db.execute('PRAGMA table_info(credentials)')) != COLUMNS:
            raise ValueError('unsupported-credential-schema')
        rows = db.execute('SELECT '+','.join(COLUMNS)+' FROM credentials ORDER BY credential_id LIMIT ?',
                          (MAX_CREDENTIALS+1,)).fetchall()
        if len(rows)>MAX_CREDENTIALS:
            raise ValueError('identity-credential-limit')
        result = []
        for row in rows:
            value = dict(zip(COLUMNS,row))
            if not isinstance(value['public_key'],bytes):
                raise ValueError('invalid-credential-public-key')
            value['public_key'] = base64.b64encode(value['public_key']).decode()
            result.append(value)
        return result
    finally:
        db.close()


def snapshot(root):
    tree = Files(root)
    try:
        hostname = tree.read('etc/hostname')
        if hostname is None or hostname['uid']!=0 or hostname['mode']!=0o644:
            raise ValueError('trusted-hostname-required')
        hostname = base64.b64decode(hostname['data']).decode('ascii').removesuffix('\n')
        if not re.fullmatch('[a-z](?:[a-z0-9-]{0,30}[a-z0-9])?',hostname):
            raise ValueError('invalid-export-hostname')
        source = {path:tree.read(path) for path in KEY_PATHS}
        for path,value in source.items():
            owner = 0 if path.startswith('etc/') else 1000
            mode = 0o644 if path.endswith(('.pub','.crt')) else 0o600
            # Caddy commonly writes public certificates with private mode too.
            modes = {mode,0o600} if path.endswith('.crt') else {mode}
            if value is None or value['uid']!=owner or value['gid']!=owner or value['mode'] not in modes:
                raise ValueError('private-export-key-metadata-required')
        files = {path:base64.b64decode(value['data']) for path,value in source.items()}
        rows = read_database(tree)
        if any(tree.read(path)!=value for path,value in source.items()):
            raise ValueError('identity-changed-during-export')
        return make_bundle(hostname,files,rows)
    finally:
        tree.close()


def write_private(directory, raw, selected):
    # Descriptor traversal refuses writable/symlinked destination parents. A FAT
    # USB is not a private export destination; prepare setup media separately.
    path = Path(directory)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('absolute-private-export-directory-required')
    fd = os.open('/',os.O_RDONLY|os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd); fd = child
            info = os.fstat(fd)
            if info.st_uid!=0 or info.st_mode&0o022:
                raise ValueError('trusted-export-parent-required')
        if stat.S_IMODE(os.fstat(fd).st_mode)!=0o700:
            raise ValueError('private-export-directory-required')
        payloads = {'steve-identity-v1.json':raw,
                    'identity-recovery-selection.json':(json.dumps({'identityRecovery':selected},sort_keys=True)+'\n').encode()}
        for name in payloads:
            try:os.stat(name,dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError:continue
            raise ValueError('existing-identity-export-refused')
        # Exclusive files are retained on any failure; never overwrite a prior
        # export or erase a possibly complete recovery copy to retry.
        for name,data in payloads.items():
            out = os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
            with os.fdopen(out,'wb') as stream:
                stream.write(data); stream.flush(); os.fchmod(stream.fileno(),0o600); os.fsync(stream.fileno())
            inp = os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
            with os.fdopen(inp,'rb') as stream:
                if stream.read(len(data)+1)!=data:raise ValueError('private-export-readback-failed')
        os.fsync(fd)
    finally:
        os.close(fd)


def main():
    if os.geteuid()!=0 or len(sys.argv)!=3 or sys.argv[1]!='--private-directory':
        raise ValueError('root-private-export-invocation-required')
    for unit in ('steve5150-app.service','steve5150-caddy.service','steve5150-remote.service',
                 'steve5150-tailnet.service','steve-wifi-session.service','steve-upload-wifi.service'):
        result = subprocess.run(['/usr/bin/systemctl','show',unit,'--property=LoadState,ActiveState','--no-pager'],
                                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=15)
        state = dict(line.split('=',1) for line in result.stdout.decode().splitlines() if '=' in line)
        if state.get('ActiveState') not in ('inactive','failed') or state.get('LoadState') not in ('loaded','not-found'):
            raise ValueError('identity-services-must-be-quiesced')
    raw, selected = snapshot('/')
    write_private(sys.argv[2],raw,selected)
    print('PASS: private identity export readback verified; no services, networking or setup media changed')


if __name__=='__main__':
    try:main()
    except Exception:raise SystemExit('Private identity export refused; retained files need owner review. No secret details displayed.') from None
