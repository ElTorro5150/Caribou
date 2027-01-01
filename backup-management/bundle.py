"""Private data-only backup format. No live paths, mounts, services or extraction.

The caller supplies already admitted regular-file streams. Recovery never runs
code from these archives. A separate privileged controller owns drive admission,
service quiescence, identity validation and the live restore transaction.
"""
import datetime
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tarfile
import tempfile

MAX_TOTAL = 8 * 1024**3
MAX_PHOTO = 50 * 1024**2
MAX_FILES = 50000
MAX_MANIFEST = 8 * 1024**2
SETTINGS = {'display_schedule.json', 'weather_settings.json', 'startup_splash.json', 'slideshow.json'}
RECOVERY = {'config.env', 'frame.json', 'authorized_keys', 'network-baseline.tar'}


def limit(name):
    path = PurePosixPath(name)
    if not isinstance(name, str) or str(path) != name or path.is_absolute() or '\\' in name or '\x00' in name or '..' in path.parts:
        raise ValueError('unsafe backup name')
    if name in ('identity.json', 'identity-selection.json'):
        return 131072
    if len(path.parts) == 2:
        kind, leaf = path.parts
        if kind == 'photos' and not leaf.startswith('.') and len(leaf.encode('utf-8')) <= 100 and path.suffix.lower() in {'.jpg', '.jpeg', '.png', '.heic', '.heif'}:
            return MAX_PHOTO
        if kind == 'settings' and leaf in SETTINGS:
            return 65536
        if kind == 'recovery' and leaf in RECOVERY:
            return 8 * 1024**2 if leaf == 'network-baseline.tar' else 65536
    raise ValueError('unexpected backup member')


def local_limit(name):
    # Additional settings are admitted only by the OPi local restore path.
    if name in ('settings/wifi_strength.json', 'settings/matter_labels.json', 'settings/slideshow.json'):
        return 2048
    return limit(name)


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result: raise ValueError('duplicate manifest key')
        result[k] = v
    return result


def tar_preflight(path, *, local_snapshot=False):
    """Reject extensions/links/oversized headers before tarfile parses any member."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_TOTAL + MAX_MANIFEST + (MAX_FILES+1)*1024 + 10240:
            raise ValueError('bounded regular backup required')
        offset, count = 0, 0
        while offset < info.st_size:
            stream.seek(offset); header = stream.read(512)
            if len(header) != 512: raise ValueError('truncated backup header')
            if not any(header):
                # tar padding is zero only; no appended second archive.
                for block in iter(lambda: stream.read(1024**2), b''):
                    if any(block): raise ValueError('unexpected trailing backup data')
                return
            pax = local_snapshot and header[156:157] == b'x'
            if (not pax and header[156:157] not in (b'0', b'\0')) or header[257:263] != b'ustar\0':
                raise ValueError('plain USTAR files required')
            size_text = header[124:136].strip(b'\0 ')
            if not re.fullmatch(b'[0-7]+', size_text): raise ValueError('invalid tar size')
            size = int(size_text, 8)
            if size > max(MAX_MANIFEST, MAX_PHOTO): raise ValueError('oversized tar member')
            if pax and (size > 16384 or b"GNU.sparse" in stream.read(size)):
                raise ValueError('untrusted extended header')
            offset += 512 + ((size + 511)//512)*512; count += 1
            if count > MAX_FILES+1 or offset > info.st_size: raise ValueError('invalid tar bounds')
        raise ValueError('backup terminator missing')


def read_manifest(archive):
    members = archive.getmembers()
    if len(members) > MAX_FILES + 1:
        raise ValueError('backup file count exceeded')
    names = [m.name for m in members]
    if len(names) != len(set(names)) or any(not m.isfile() or m.sparse is not None for m in members):
        raise ValueError('regular unique members required')
    record = archive.getmember('manifest.json')
    if not 1 <= record.size <= MAX_MANIFEST:
        raise ValueError('bounded manifest required')
    manifest = json.loads(archive.extractfile(record).read(), object_pairs_hook=unique)
    if not isinstance(manifest, dict) or set(manifest) != {'schema', 'createdAt', 'files'} or type(manifest['schema']) is not int or manifest['schema'] != 1:
        raise ValueError('unsupported backup schema')
    stamp = datetime.datetime.fromisoformat(manifest['createdAt'])
    if stamp.utcoffset() != datetime.timedelta(0):
        raise ValueError('UTC backup timestamp required')
    entries = manifest['files']
    if not isinstance(entries, dict) or set(names) != {'manifest.json', *entries}:
        raise ValueError('manifest inventory mismatch')
    if not {'identity.json', 'identity-selection.json'} <= set(entries):
        raise ValueError('recoverable identity required')
    total = 0
    for name, entry in entries.items():
        cap = limit(name)
        if not isinstance(entry, dict) or set(entry) != {'bytes', 'sha256'} or type(entry['bytes']) is not int or not 0 <= entry['bytes'] <= cap:
            raise ValueError('invalid file size')
        if not isinstance(entry['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', entry['sha256']):
            raise ValueError('invalid digest')
        if archive.getmember(name).size != entry['bytes']:
            raise ValueError('member size mismatch')
        total += entry['bytes']
    if total > MAX_TOTAL:
        raise ValueError('backup size exceeded')
    return manifest


def verify(path, expected=None):
    """Read every payload byte before reporting a usable backup; never extract."""
    tar_preflight(path)
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024**2), b''): digest.update(block)
    if expected is not None and digest.hexdigest() != expected:
        raise ValueError('whole backup checksum mismatch')
    with tarfile.open(path, 'r:') as archive:
        manifest = read_manifest(archive)
        for name, entry in manifest['files'].items():
            sha = hashlib.sha256()
            with archive.extractfile(name) as stream:
                for block in iter(lambda: stream.read(1024**2), b''): sha.update(block)
            if sha.hexdigest() != entry['sha256']:
                raise ValueError('backup file checksum mismatch')
    return {'sha256': digest.hexdigest(), 'createdAt': manifest['createdAt'],
            'photoCount': sum(name.startswith('photos/') for name in manifest['files']),
            'settingsCount': sum(name.startswith('settings/') for name in manifest['files']),
            'files': len(manifest['files'])}


def create(destination, sources, created_at=None):
    """Exclusive final name, private mode, fsync and full readback; no pruning.

    Sources map archive names to bytes or already admitted regular-file paths.
    This low-level API is never exposed through the touchscreen protocol.
    """
    destination = Path(destination)
    if destination.exists() or destination.is_symlink() or len(sources) > MAX_FILES:
        raise ValueError('exclusive bounded backup required')
    entries = {}
    with tempfile.TemporaryDirectory(prefix='.steve-backup-', dir=destination.parent) as stage_name:
        stage = Path(stage_name)
        os.chmod(stage, 0o700)
        total = 0
        for index, (name, source) in enumerate(sorted(sources.items())):
            cap = limit(name)
            target = stage / str(index)
            sha, size = hashlib.sha256(), 0
            src = (io.BytesIO(source) if isinstance(source, bytes) else
                   os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb'))
            before = None if isinstance(source, bytes) else os.fstat(src.fileno())
            if before is not None and (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1):
                src.close(); raise ValueError('regular source required')
            with src, target.open('xb') as out:
                os.chmod(target, 0o600)
                for block in iter(lambda: src.read(1024**2), b''):
                    size += len(block); total += len(block)
                    if size > cap or total > MAX_TOTAL: raise ValueError('backup size exceeded')
                    sha.update(block); out.write(block)
                if before is not None:
                    after = os.fstat(src.fileno())
                    signature = lambda i: (i.st_dev, i.st_ino, i.st_size, i.st_mtime_ns, i.st_ctime_ns)
                    if size != before.st_size or signature(before) != signature(after):
                        raise ValueError('backup source changed')
            entries[name] = {'bytes': size, 'sha256': sha.hexdigest()}
        stamp = created_at or datetime.datetime.now(datetime.timezone.utc).isoformat()
        manifest = json.dumps({'schema': 1, 'createdAt': stamp, 'files': entries}, sort_keys=True).encode()
        if len(manifest) > MAX_MANIFEST: raise ValueError('manifest limit exceeded')
        pending = stage / 'pending.tar'
        with tarfile.open(pending, 'w', format=tarfile.USTAR_FORMAT) as archive:
            member = tarfile.TarInfo('manifest.json'); member.size = len(manifest); member.mode = 0o600
            archive.addfile(member, io.BytesIO(manifest))
            for index, name in enumerate(sorted(sources)):
                archive.add(stage / str(index), arcname=name, recursive=False)
        os.chmod(pending, 0o600)
        summary = verify(pending)
        with pending.open('rb') as stream: os.fsync(stream.fileno())
        os.link(pending, destination)  # O_EXCL semantics; retains any previous backup.
        pending.unlink()
        directory = os.open(destination.parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try: os.fsync(directory)
        finally: os.close(directory)
        if verify(destination, summary['sha256']) != summary:
            raise ValueError('backup readback failed')
        return summary
