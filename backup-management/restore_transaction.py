"""Confined data-file restore with durable preimages and replayable rollback.

Library only. The controller must quiesce writers, validate the bundle/identity,
admit the external checkpoint and install a boot recovery guard before use.
"""
import io
import json
import os
import secrets
import stat
from bundle import limit, local_limit
import hashlib

MAX_JOURNAL = 8 * 1024**2


def digest(directory, name):
    try: fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError: return None
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 50*1024**2:
            raise ValueError('bounded regular restore file required')
        sha = hashlib.sha256()
        for block in iter(lambda: stream.read(1024**2), b''): sha.update(block)
        after = os.fstat(stream.fileno())
        if (info.st_size,info.st_mtime_ns,info.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):
            raise ValueError('restore file changed')
        return sha.hexdigest()


def merge_slideshow(before, preferences):
    """Only import public fields. Keep this frame's other persisted scene state."""
    scene = json.loads(before) if before is not None else {}
    settings = json.loads(preferences)
    if not isinstance(scene, dict) or not isinstance(settings, dict) or set(settings) != {'interval', 'imageOrder'}:
        raise ValueError('Unexpected slideshow settings')
    scene.update(cycleSeconds=settings['interval'], imageOrder=settings['imageOrder'])
    if 'refreshInterval' in scene:
        scene['refreshInterval'] = settings['interval']
    return json.dumps(scene, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()


class Transaction:
    def __init__(self, roots, checkpoint, *, owner_uid=1000, owner_gid=1000,
                 database_name='steve5150.sqlite3', weather_root=None, frame_root=None):
        self.frame_root = frame_root
        self.roots, self.store = {}, None
        self.owner_uid, self.owner_gid = owner_uid, owner_gid
        if database_name not in ('steve5150.sqlite3', 'ssmp.sqlite3'):
            raise ValueError('fixed restore database name required')
        self.database_name = database_name
        try:
            if set(roots) != {'photos', 'settings'}: raise ValueError('fixed restore roots required')
            owners={owner_uid} if os.geteuid()==0 else {os.geteuid()}
            for key, path in roots.items(): self.roots[key] = self.directory(path, owners)
            if weather_root is not None:
                self.roots['weather'] = self.directory(weather_root, owners)
            self.store = self.directory(checkpoint, {os.geteuid()})
        except BaseException:
            self.close(); raise

    @staticmethod
    def directory(path, owners, *, modes=(0o700,)):
        from pathlib import Path
        path=Path(path)
        if not path.is_absolute() or '..' in path.parts:raise ValueError('absolute fixed directory required')
        fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            for part in path.parts[1:]:
                child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                os.close(fd);fd=child
        except BaseException:os.close(fd);raise
        info = os.fstat(fd)
        if info.st_uid not in owners or stat.S_IMODE(info.st_mode) not in modes:
            os.close(fd); raise ValueError('private restore directory required')
        return fd

    def close(self):
        for fd in self.roots.values(): os.close(fd)
        self.roots = {}
        if self.store is not None: os.close(self.store); self.store = None

    def target(self, key):
        if key == 'database/steve5150.sqlite3': return self.roots['settings'], self.database_name, 262144
        if self.frame_root is not None and key == 'settings/slideshow.json':
            if 'frame' not in self.roots:
                # The systemd FrameOS StateDirectory can be 0755. Only this
                # fixed file may be replaced. Reject group/other write access.
                uid = self.owner_uid if os.geteuid() == 0 else os.geteuid()
                self.roots['frame'] = self.directory(self.frame_root, {uid}, modes=(0o700, 0o750, 0o755))
            # The local before-image may contain a large playlist. The archive
            # only supplies a separately bounded interval and order.
            return self.roots['frame'], 'scene-7a78b1af-7446-4c63-9ac2-1a07a52d5c72.json', 16 * 1024**2
        cap = local_limit(key) if self.frame_root is not None else limit(key)
        role, name = key.split('/')
        if key == 'settings/weather_settings.json' and 'weather' in self.roots:
            role = 'weather'
        if role not in self.roots: raise ValueError('restore target refused')
        return self.roots[role], name, cap

    def write(self, directory, name, source, cap, owner):
        temporary = '.steve-restore-'+secrets.token_hex(12)
        try:
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            with os.fdopen(fd, 'wb') as out:
                os.fchmod(out.fileno(), 0o600)
                if os.geteuid() == 0: os.fchown(out.fileno(), owner, self.owner_gid if owner else 0)
                size = 0
                for block in iter(lambda: source.read(1024**2), b''):
                    size += len(block)
                    if size > cap: raise ValueError('restore size limit')
                    out.write(block)
                out.flush(); os.fsync(out.fileno())
            os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try: os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError: pass

    def save(self, journal):
        data = json.dumps(journal, sort_keys=True).encode()
        self.write(self.store, 'journal.json', io.BytesIO(data), MAX_JOURNAL, os.geteuid())

    def load(self):
        fd = os.open('journal.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.store)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > MAX_JOURNAL:
                raise ValueError('private restore journal required')
            j = json.load(stream)
        if set(j) != {'schema', 'phase', 'entries'} or type(j['schema']) is not int or type(j['schema']) is not int or j['schema'] != 1 or j['phase'] not in {'prepared', 'applying', 'complete', 'recovered'}:
            raise ValueError('restore journal schema')
        if not isinstance(j['entries'], list) or len(j['entries']) > 50000:
            raise ValueError('restore journal inventory')
        keys = []
        for index, entry in enumerate(j['entries']):
            if not isinstance(entry, dict) or set(entry) != {'key', 'before', 'after'}: raise ValueError('restore entry schema')
            self.target(entry['key']); keys.append(entry['key'])
            for field in ('before', 'after'):
                value = entry[field]
                if value is not None:
                    if not isinstance(value, str) or len(value) != 64 or any(c not in '0123456789abcdef' for c in value):
                        raise ValueError('restore digest schema')
                    if digest(self.store, '%s-%d' % (field, index)) != value:
                        raise ValueError('checkpoint checksum mismatch')
        if len(keys) != len(set(keys)): raise ValueError('duplicate restore entry')
        return j

    def prepare(self, plan):
        try: os.stat('journal.json', dir_fd=self.store, follow_symlinks=False)
        except FileNotFoundError: pass
        else: raise ValueError('existing restore checkpoint retained')
        if not isinstance(plan, dict) or len(plan) > 50000: raise ValueError('bounded restore plan required')
        j = {'schema': 1, 'phase': 'prepared', 'entries': []}
        for index, (key, value) in enumerate(sorted(plan.items())):
            directory, name, cap = self.target(key)
            before = digest(directory, name)
            if before is not None:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
                with os.fdopen(fd, 'rb') as stream: self.write(self.store, 'before-%d' % index, stream, cap, os.geteuid())
                if digest(self.store, 'before-%d' % index) != before or digest(directory, name) != before:
                    raise ValueError('source changed before checkpoint')
            if self.frame_root is not None and key == 'settings/slideshow.json':
                if not isinstance(value, bytes) or len(value) > local_limit(key):
                    raise ValueError('Invalid slideshow preference data')
                current = None
                if before is not None:
                    fd = os.open('before-%d' % index, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=self.store)
                    with os.fdopen(fd, 'rb') as stream:
                        current = stream.read(cap)
                value = merge_slideshow(current, value)
            after = None
            if value is not None:
                stream = io.BytesIO(value) if isinstance(value, bytes) else os.fdopen(os.open(value, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb')
                with stream:
                    if not isinstance(value, bytes) and not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                        raise ValueError('regular restore input required')
                    self.write(self.store, 'after-%d' % index, stream, cap, os.geteuid())
                after = digest(self.store, 'after-%d' % index)
            j['entries'].append({'key': key, 'before': before, 'after': after})
        self.save(j)
        return self.load()

    def replace(self, entry, index, field):
        directory, name, cap = self.target(entry['key'])
        desired, current = entry[field], digest(directory, name)
        if current == desired: return
        if current not in (entry['before'], entry['after']): raise ValueError('newer owner edit retained for review')
        if desired is None:
            os.unlink(name, dir_fd=directory); os.fsync(directory)
        else:
            fd = os.open('%s-%d' % (field, index), os.O_RDONLY | os.O_NOFOLLOW, dir_fd=self.store)
            with os.fdopen(fd, 'rb') as stream: self.write(directory, name, stream, cap, self.owner_uid)
        if digest(directory, name) != desired: raise ValueError('live restore readback mismatch')

    def apply(self, fault=None):
        j = self.load()
        if j['phase'] != 'prepared': raise ValueError('prepared restore required')
        j['phase'] = 'applying'; self.save(j)
        for index, entry in enumerate(j['entries']):
            self.replace(entry, index, 'after')
            if fault: fault(index)
        j['phase'] = 'complete'; self.save(j)

    def recover(self, force=False):
        j = self.load()
        if j['phase'] == 'recovered' or (j['phase'] == 'complete' and not force): return
        for index in reversed(range(len(j['entries']))): self.replace(j['entries'][index], index, 'before')
        j['phase'] = 'recovered'; self.save(j)
