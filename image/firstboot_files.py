"""Replayable private first-boot file transaction; no service/network commands.

Library only: a reviewed first-boot consumer must keep all access masked until
this transaction AND subsequent identity/service preparation have succeeded.
"""
import base64
import hashlib
import json
import os
from pathlib import PurePosixPath
import secrets
import stat

ALLOWED_PATHS = {
    'etc/hostname', 'etc/hosts', 'etc/shadow',
    'var/lib/steve-network-reset/enrollment.json',
    'etc/NetworkManager/system-connections/steve-owner.nmconnection',
    'home/sonic/.ssh/authorized_keys',
    'srv/frameos/state/frameos/frame.json',
    'srv/frameos/steve5150/config.env', 'srv/frameos/steve5150/Caddyfile',
    'etc/ssh/ssh_host_ed25519_key', 'etc/ssh/ssh_host_ed25519_key.pub',
    'srv/frameos/releases/source-d553cc9a/scenes.json',
    'srv/frameos/state/steve5150/app/steve5150.sqlite3',
    'srv/frameos/state/steve5150/caddy-data/.steve-identity-clock-pending',
    *('srv/frameos/state/steve5150/caddy-data/caddy/pki/authorities/local/'+name
      for name in ('root.crt','root.key','intermediate.crt','intermediate.key')),
}

def validate_after(path, value):
    if path not in ALLOWED_PATHS or not isinstance(value, dict) or set(value) != {'data','mode','uid','gid'}:
        raise ValueError('invalid-plan-file')
    if value['mode'] not in (0o600,0o640,0o644) or value['uid'] not in (os.geteuid(),1000) or value['gid'] not in (os.getegid(),1000,42):
        raise ValueError('invalid-plan-metadata')
    limit=262144 if path.endswith(('/scenes.json','/steve5150.sqlite3')) else 65536
    if len(base64.b64decode(value['data'], validate=True)) > limit:
        raise ValueError('oversized-plan-file')

class Files:
    def __init__(self, root):
        self.root = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        if os.fstat(self.root).st_uid != os.geteuid():
            self.close()
            raise ValueError('untrusted-root-owner')

    def close(self):
        if self.root is not None:
            os.close(self.root)
            self.root = None

    def parent(self, relative):
        path = PurePosixPath(relative)
        if path.is_absolute() or '..' in path.parts or not path.parts or str(path) != relative:
            raise ValueError('invalid-relative-path')
        fd = os.dup(self.root)
        try:
            for part in path.parts[:-1]:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = child
            return fd, path.name
        except BaseException:
            os.close(fd)
            raise

    def read(self, relative):
        directory, name = self.parent(relative)
        try:
            try:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
            except FileNotFoundError:
                return None
            try:
                info = os.fstat(fd)
                limit = 2097152 if relative == 'var/lib/steve-firstboot/transaction.json' else 262144
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
                    raise ValueError('unsafe-existing-file')
                data = b''
                while True:
                    chunk = os.read(fd, 65536)
                    if not chunk: break
                    data += chunk
                    if len(data) > limit: raise ValueError('oversized-existing-file')
                return {'data':base64.b64encode(data).decode(), 'mode':stat.S_IMODE(info.st_mode),
                        'uid':info.st_uid, 'gid':info.st_gid}
            finally:
                os.close(fd)
        finally:
            os.close(directory)

    def write(self, relative, value):
        directory, name = self.parent(relative)
        temporary = '.steve-txn-' + secrets.token_hex(12)
        try:
            # Refuse existing symlinks/hardlinks before any replacement.
            self.read(relative)
            if value is None:
                try: os.unlink(name, dir_fd=directory)
                except FileNotFoundError: pass
            else:
                data = base64.b64decode(value['data'], validate=True)
                limit = 2097152 if relative == 'var/lib/steve-firstboot/transaction.json' else 262144
                if len(data) > limit: raise ValueError('oversized-write')
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
                try:
                    with os.fdopen(fd, 'wb', closefd=False) as out:
                        out.write(data)
                        out.flush()
                        os.fchmod(fd, value['mode'])
                        os.fchown(fd, value['uid'], value['gid'])
                        os.fsync(fd)
                finally:
                    os.close(fd)
                os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try: os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError: pass
            os.close(directory)

def record(data, mode=0o600, uid=0, gid=0):
    return {'data':base64.b64encode(data).decode(), 'mode':mode, 'uid':uid, 'gid':gid}

def apply(root, input_bytes, plan, fault=None):
    """Apply an allowlisted caller plan, durable replay after interrupted writes.

    Existing parent directories must be prepared by the trusted image assembler.
    Journal is root-private and includes secrets; never log or bundle its contents.
    A synchronous failure restores originals. Power interruption replays exactly
    the saved plan on next invocation, retaining the same generated identities.
    """
    journal_path = 'var/lib/steve-firstboot/transaction.json'
    tree = Files(root)
    try:
        directory, unused = tree.parent(journal_path)
        try:
            info = os.fstat(directory)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError('unsafe-private-journal-directory')
        finally: os.close(directory)
        digest = hashlib.sha256(input_bytes).hexdigest()
        saved = tree.read(journal_path)
        if saved is not None:
            if saved['uid'] != os.geteuid() or saved['mode'] != 0o600:
                raise ValueError('unsafe-private-journal')
            journal = json.loads(base64.b64decode(saved['data']))
            if not isinstance(journal, dict) or journal.get('schema') != 1 or not isinstance(journal.get('files'), list):
                raise ValueError('invalid-private-journal')
            if journal.get('inputDigest') != digest:
                raise ValueError('different-setup-refused')
            if journal['state'] == 'files-committed':
                for item in journal['files']:
                    validate_after(item['path'], item['after'])
                    if tree.read(item['path']) != item['after']:
                        raise ValueError('committed-files-changed')
                return 'already-committed'
            if journal['state'] not in ('prepared', 'rolled-back'):
                raise ValueError('journal-needs-review')
        else:
            if journal_path in plan or not plan or len(plan) > 24:
                raise ValueError('invalid-plan')
            for path, value in plan.items():
                validate_after(path, value)
            journal = {'schema':1, 'inputDigest':digest, 'state':'prepared',
                       'files':[{'path':p,'before':tree.read(p),'after':v} for p,v in plan.items()]}
        for item in journal['files']:
            validate_after(item['path'], item['after'])
        def save():
            payload = json.dumps(journal, separators=(',',':')).encode()
            tree.write(journal_path, record(payload, uid=os.geteuid(), gid=os.getegid()))
        save()
        for item in journal['files']:
            existing = tree.read(item['path'])
            if existing not in (item['before'], item['after']):
                raise ValueError('unexpected-external-file-change')
        try:
            for index, item in enumerate(journal['files']):
                tree.write(item['path'], item['after'])
                if fault: fault(index)
            for item in journal['files']:
                if tree.read(item['path']) != item['after']:
                    raise ValueError('file-readback-mismatch')
            journal['state'] = 'files-committed'
            save()
        except Exception:
            for item in reversed(journal['files']):
                tree.write(item['path'], item['before'])
            journal['state'] = 'rolled-back'
            save()
            raise RuntimeError('firstboot-files-rolled-back') from None
        return 'committed'
    finally:
        tree.close()
