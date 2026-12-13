"""Explicit root-only drive enrollment. No discovery-based auto-selection.

Publication of the enrollment record is the commit boundary. Before that point
recovery removes only this operation's exact new configuration files. After it,
recovery completes enrollment without deleting archives. The timer stays off
until a new-format backup has been verified on this frame.
"""
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys

if __name__ == '__main__':
    if os.geteuid() != 0:
        raise SystemExit('Owner-authenticated root commissioning required')
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import worker
    worker.verify_code()
    sys.path[:0] = ['/usr/lib/steve-firstboot', '/srv/frameos/steve5150/app']

from enrollment import render
import storage
from linux_adapter import directory, atomic, LinuxAdapter

TARGETS = {'mount': 'etc/systemd/system/mnt-stevebackup.mount',
           'timer': 'etc/systemd/system/steve-touch-backup.timer.d/enrolled-timezone.conf',
           'enrollment': 'etc/steve-backup-drive.json'}
MODES = {'mount': 0o644, 'timer': 0o644, 'enrollment': 0o600}


def parent(path):
    for p in (path, *path.parents):
        info = p.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError('trusted enrollment configuration parent required')


def publish_new(path, data, mode):
    parent(path.parent)
    temporary = path.with_name('.commission-'+os.urandom(12).hex())
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        with os.fdopen(fd, 'wb') as out:
            os.fchmod(out.fileno(), mode)
            out.write(data); out.flush(); os.fsync(out.fileno())
        os.link(temporary, path)  # Refuse all existing files and links.
    finally:
        temporary.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)
    if storage.private_read(path, mode=mode) != data:
        raise ValueError('enrollment readback failed')


class Backend:
    def __init__(self, root=Path('/')):
        self.root = Path(root)
        self.state = directory(self.root/'var/lib/steve-backup-panel')

    def validate_device(self, config):
        return storage.device(config)

    def unmounted(self, config):
        expected = self.validate_device(config)
        rows = json.loads(storage.run('/usr/bin/findmnt', '-J', '-o', 'TARGET,MAJ:MIN').stdout)['filesystems']
        def flatten(items):
            for item in items:
                yield item
                yield from flatten(item.get('children', []))
        number = '%d:%d' % (os.major(expected), os.minor(expected))
        if any(item.get('maj:min') == number for item in flatten(rows)):
            raise ValueError('leave existing owner mounts unchanged')

    def reload(self): storage.run('/usr/bin/systemctl', 'daemon-reload')

    def mount(self, config):
        return storage.ensure_mounted(config)

    def existing_namespace(self, namespace, config):
        # A fresh flash intentionally has no drive enrollment. An explicitly
        # selected drive can be re-enrolled only after a complete new-format
        # archive independently matches this frame's current CA and SSH identity.
        directory(namespace)
        class Reader(LinuxAdapter):
            def mounted(inner):
                if storage.admitted_mount(config) != namespace:
                    raise ValueError('selected namespace changed')
                return directory(namespace)
        return Reader(self.root).latest_verified(create_directories=False)

    def unmount_ours(self, config):
        # A failed mount request can still have mounted the device. Verify the
        # actual device and safe options before stopping this fixed unit.
        result = os.path.ismount(storage.MOUNT)
        if result:
            storage.admitted_mount(config)
            storage.run('/usr/bin/systemctl', 'stop', 'mnt-stevebackup.mount')

    def verified_backup(self):
        adapter = LinuxAdapter(self.root)
        latest = adapter.latest_verified()
        last = adapter.record('last-backup')
        if not last or any(last.get(k) != latest[k] for k in ('archive', 'sha256')):
            raise ValueError('new verified backup required before nightly enablement')

    def enable_timer(self):
        storage.run('/usr/bin/systemctl', 'enable', '--now', 'steve-touch-backup.timer')
        if storage.run('/usr/bin/systemctl', 'is-active', 'steve-touch-backup.timer').stdout.strip() != 'active':
            raise ValueError('nightly timer activation failed')


class Manager:
    def __init__(self, backend):
        self.io = backend
        self.retain = backend.state/'drive-enrollment-v1'

    def save(self, value): atomic(self.retain/'journal.json', (json.dumps(value, sort_keys=True)+'\n').encode())

    def load(self):
        directory(self.retain)
        value = json.loads(storage.private_read(self.retain/'journal.json'))
        if not isinstance(value, dict) or set(value) != {'schema', 'state', 'mountRequested', 'plan'} or type(value['schema']) is not int or value['schema'] != 1 or type(value['mountRequested']) is not bool:
            raise ValueError('fixed enrollment journal required')
        if value['state'] not in ('preparing', 'prepared', 'enabled', 'recovered'):
            raise ValueError('fixed enrollment phase required')
        if not isinstance(value['plan'], dict) or set(value['plan']) != {'uuid', 'partitionBytes', 'diskBytes', 'timezone'}:
            raise ValueError('fixed enrollment plan required')
        return value

    def wanted(self, plan):
        return render(plan['uuid'], plan['partitionBytes'], plan['diskBytes'], plan['timezone'])

    def prepare(self, plan, fault=lambda phase: None):
        data = self.wanted(plan)
        config = json.loads(data['enrollment'])
        parent(self.io.root/'etc/systemd/system')
        for target in TARGETS.values():
            p = self.io.root/target
            if p.exists() or p.is_symlink(): raise ValueError('existing enrollment must be reviewed')
        if self.retain.exists() or self.retain.is_symlink():
            raise ValueError('retained enrollment operation already exists')
        self.io.unmounted(config)
        mountpoint = self.io.root/'mnt/stevebackup'
        parent(mountpoint.parent)
        if mountpoint.exists() or mountpoint.is_symlink():
            parent(mountpoint)
            if os.path.ismount(mountpoint) or any(mountpoint.iterdir()):
                raise ValueError('empty unmounted mountpoint required')
        else: mountpoint.mkdir(mode=0o755)
        self.retain.mkdir(mode=0o700)
        value = {'schema': 1, 'state': 'preparing', 'mountRequested': False, 'plan': plan}
        self.save(value)
        try:
            publish_new(self.io.root/TARGETS['mount'], data['mount'], MODES['mount'])
            fault('mount-unit')
            self.io.reload()
            value['mountRequested'] = True; self.save(value)
            namespace = self.io.mount(config)
            if namespace.exists() or namespace.is_symlink():
                self.io.existing_namespace(namespace, config)
            else:
                directory(namespace)
            fault('namespace')
            drop = (self.io.root/TARGETS['timer']).parent
            if not drop.exists(): drop.mkdir(mode=0o755)
            parent(drop)
            publish_new(self.io.root/TARGETS['timer'], data['timer'], MODES['timer'])
            fault('timer-config')
            # Only now can status or a manual backup consider the disk enrolled.
            publish_new(self.io.root/TARGETS['enrollment'], data['enrollment'], MODES['enrollment'])
            fault('commit')
            value['state'] = 'prepared'; self.save(value)
            self.io.reload()
            return {'state': 'backup-drive-enrolled', 'nightlyEnabled': False}
        except BaseException:
            self.recover()
            raise

    def recover(self):
        if not self.retain.exists(): return
        value = self.load()
        if value['state'] in ('prepared', 'enabled', 'recovered'): return
        data = self.wanted(value['plan'])
        config_path = self.io.root/TARGETS['enrollment']
        if config_path.exists() or config_path.is_symlink():
            # Complete a committed operation; never erase a subsequently created
            # backup or revoke enrollment because power failed after publication.
            for name in TARGETS:
                if storage.private_read(self.io.root/TARGETS[name], mode=MODES[name]) != data[name]:
                    raise ValueError('committed configuration changed; retained for review')
            value['state'] = 'prepared'; self.save(value)
            self.io.reload(); return
        if value['mountRequested']:
            self.io.unmount_ours(json.loads(data['enrollment']))
        for name in ('timer', 'mount'):
            path = self.io.root/TARGETS[name]
            if path.exists() or path.is_symlink():
                if storage.private_read(path, mode=MODES[name]) != data[name]:
                    raise ValueError('new configuration changed; retained for review')
                path.unlink()
        self.io.reload()
        value['state'] = 'recovered'; self.save(value)

    def finish(self):
        value = self.load()
        if value['state'] not in ('prepared', 'enabled'):
            raise ValueError('completed enrollment required')
        data = self.wanted(value['plan'])
        for name in TARGETS:
            if storage.private_read(self.io.root/TARGETS[name], mode=MODES[name]) != data[name]:
                raise ValueError('enrollment configuration changed')
        self.io.verified_backup()
        self.io.enable_timer()
        value['state'] = 'enabled'; self.save(value)
        return {'state': 'verified-backup-and-nightly-ready', 'nightlyEnabled': True}


def main():
    if os.geteuid() != 0: raise ValueError('owner-authenticated root commissioning required')
    backend = Backend()
    fd = os.open(backend.state/'operation.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manager = Manager(backend)
        if sys.argv[1:] == ['recover']:
            manager.recover(); result = {'state': 'enrollment-recovery-checked'}
        elif sys.argv[1:] == ['finish']:
            result = manager.finish()
        elif len(sys.argv) == 6 and sys.argv[1] == 'prepare':
            for unit in ('steve-backup.timer', 'steve-backup.service',
                         'steve-touch-backup.service', 'steve-touch-backup-nightly.service'):
                state = storage.run('/usr/bin/systemctl', 'show', unit, '--property=ActiveState', '--value').stdout.strip()
                if state not in ('inactive', 'failed'):
                    raise ValueError('existing backup operation or timer must be reviewed first')
            device, partition, disk, zone = sys.argv[2:]
            if not re.fullmatch('/dev/sd[a-z]+[0-9]+', device): raise ValueError('explicit USB partition required')
            rows = json.loads(storage.run('/usr/bin/lsblk', '-b', '-J', '-o', 'TYPE,FSTYPE,UUID,PKNAME', device).stdout)['blockdevices']
            if len(rows) != 1 or rows[0]['type'] != 'part' or rows[0]['fstype'] != 'ext4': raise ValueError('single ext4 partition required')
            row = rows[0]
            if not re.fullmatch('sd[a-z]+', row.get('pkname', '')): raise ValueError('external parent required')
            if storage.run('/usr/bin/lsblk', '-dn', '-o', 'TRAN', '/dev/'+row['pkname']).stdout.strip() != 'usb': raise ValueError('USB transport required')
            plan = {'uuid': row['uuid'], 'partitionBytes': int(partition), 'diskBytes': int(disk), 'timezone': zone}
            config = json.loads(manager.wanted(plan)['enrollment'])
            if backend.validate_device(config) != Path(device).stat().st_rdev: raise ValueError('selected device mismatch')
            result = manager.prepare(plan)
        else: raise ValueError('fixed commissioning invocation required')
        print(json.dumps(result))
    finally: os.close(fd)


if __name__ == '__main__':
    main()
