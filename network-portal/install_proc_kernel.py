"""Recoverable boot-prefix-only correction; keeps the accepted module tree intact.

Delivery injects the new public boot hash and exact tested module inventory.
Root execution and reboot remain separate owner-present steps.
"""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import platform
import signal
import stat
import sys
import types
from pathlib import Path

BASE_HELPER = Path('/usr/local/libexec/steve-portal-kernel-rollback-v2.py')
BASE_SHA256 = 'ded3ff7b0717d7119cf3c23d51bd74c7439c68d9a82e698cd55946e2b5317f8a'
INPUT = Path('/run/steve-portal-proc-kernel-v2')
STATE = Path('/var/lib/steve-portal-proc-kernel-v2')
STORAGE = Path('/mnt/frameos')
EXTERNAL = STORAGE / '.steve-portal-proc-kernel-v2'
ROLLBACK = Path('/usr/local/libexec/steve-portal-proc-kernel-v2.py')
STATUS = Path('/run/steve-portal-proc-kernel-v2-status.json')
NEW_BOOT_SHA256 = ''
MODULES = {}
WORKING_BOOT_BYTES = 12281856


def load_base():
    # The existing reviewed root helper supplies bounded file/device access and
    # the tested durable partial-write/readback/restore transaction. Never import
    # an owner-writable module or trust a changed helper with the same name.
    for parent in BASE_HELPER.parents:
        st = parent.lstat()
        if not parent.is_dir() or parent.is_symlink() or st.st_uid != 0 or st.st_mode & 0o022:
            raise ValueError('trusted-existing-helper-parent-required')
    fd = os.open(BASE_HELPER, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        st = os.fstat(stream.fileno())
        import stat
        if not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_nlink != 1 or st.st_mode & 0o022 or st.st_size > 128 * 1024:
            raise ValueError('trusted-existing-helper-required')
        data = stream.read(128 * 1024 + 1)
    if len(data) != st.st_size or hashlib.sha256(data).hexdigest() != BASE_SHA256:
        raise ValueError('exact-reviewed-existing-helper-required')
    module = types.ModuleType('fixed_existing_kernel_transaction')
    module.__file__ = str(BASE_HELPER)
    exec(compile(data, str(BASE_HELPER), 'exec'), module.__dict__)
    return module


def report(base, state, **values):
    base.atomic(STATUS, (json.dumps({'state': state, 'modulesChanged': False,
                                   'rebootPerformed': False, **values}) + '\n').encode(), 0o644)


def verify_modules(base):
    if len(MODULES) != 10 or any('xr829' in name for name in MODULES):
        raise ValueError('exact-tested-module-inventory-required')
    tree = base.MODBASE / base.RELEASE
    base.trusted_parent(tree)
    actual = set()
    for path in tree.rglob('*'):
        import stat
        st = path.lstat()
        if st.st_uid != 0 or st.st_mode & 0o022 or not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
            raise ValueError('untrusted-tested-module-tree')
        if path.suffix == '.ko':
            actual.add(path.relative_to(tree).as_posix())
    if actual != set(MODULES):
        raise ValueError('tested-module-inventory-changed')
    for name, item in MODULES.items():
        data = base.read_file(tree / name, 32 * 1024**2)
        if len(data) != item['bytes'] or base.sha(data) != item['sha256']:
            raise ValueError('tested-module-bytes-changed')
        if base.run('/sbin/modinfo', '-F', 'vermagic', str(tree / name)).strip() != base.RELEASE + ' SMP preempt mod_unload aarch64':
            raise ValueError('tested-module-version-changed')
    base.verify_wifi_dependencies(tree, base.run('/sbin/modprobe', '-S', base.RELEASE, '--show-depends', 'xr819_wlan'))


def previous_boot(base, stock):
    base.private_directory(base.STATE)
    record = json.loads(base.read_file(base.STATE / 'private-journal.json', 16384, private=True))
    if record.get('schema') != 1 or record.get('phase') != 'committed':
        raise ValueError('accepted-kernel-installation-required')
    if record.get('originalSha256') != base.sha(stock):
        raise ValueError('original-recovery-baseline-changed')
    return record.get('candidateSha256')


@contextlib.contextmanager
def external_copy(base, working):
    """Write only through pinned directory FDs on the guarded owner-owned USB.

    The mount root belongs to sonic by design; do not chmod/chown it or treat
    arbitrary owner-writable paths as trusted root paths. All new private data
    stays inside a root-only directory, with no path traversal during writes.
    """
    if EXTERNAL.parent != STORAGE:
        raise ValueError('fixed-backup-volume-required')
    base.trusted_parent(STORAGE.parent)
    if base.run('/usr/bin/findmnt', '-n', '-M', str(STORAGE), '-o', 'FSTYPE,TARGET').split() != ['ext4', str(STORAGE)]:
        raise ValueError('guarded-ext4-backup-mount-required')
    parent_fd = os.open(STORAGE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    directory_fd = file_fd = -1
    try:
        parent_info = os.fstat(parent_fd)
        if not stat.S_ISDIR(parent_info.st_mode) or (parent_info.st_uid, parent_info.st_gid, stat.S_IMODE(parent_info.st_mode)) != (1000, 1000, 0o755):
            raise ValueError('expected-backup-volume-owner-layout-required')
        os.mkdir(EXTERNAL.name, 0o700, dir_fd=parent_fd)
        os.fsync(parent_fd)
        directory_fd = os.open(EXTERNAL.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
        directory_info = os.fstat(directory_fd)
        if not stat.S_ISDIR(directory_info.st_mode) or directory_info.st_uid != 0 or stat.S_IMODE(directory_info.st_mode) != 0o700 or directory_info.st_dev != parent_info.st_dev or os.listdir(directory_fd):
            raise ValueError('new-private-backup-directory-required')
        file_fd = os.open('working-boot.img', os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
        os.fchmod(file_fd, 0o600)
        base.write_exact(file_fd, working)
        file_info = os.fstat(file_fd)
        if not stat.S_ISREG(file_info.st_mode) or file_info.st_uid != 0 or file_info.st_nlink != 1 or stat.S_IMODE(file_info.st_mode) != 0o600 or file_info.st_size != len(working):
            raise ValueError('new-private-backup-file-required')
        if base.read_exact(file_fd, len(working)) != working:
            raise ValueError('external-working-kernel-readback-failed')
        os.fsync(directory_fd)
        os.fsync(parent_fd)

        def verify_names():
            # Detect replacement/renaming without ever following a new link.
            current_parent = STORAGE.lstat()
            current_dir = os.stat(EXTERNAL.name, dir_fd=parent_fd, follow_symlinks=False)
            current_file = os.stat('working-boot.img', dir_fd=directory_fd, follow_symlinks=False)
            if any((a.st_dev, a.st_ino, a.st_mode) != (b.st_dev, b.st_ino, b.st_mode)
                   for a, b in [(current_parent, parent_info), (current_dir, directory_info), (current_file, file_info)]):
                raise ValueError('backup-path-changed-during-private-copy')
        verify_names()
        yield verify_names
    finally:
        for fd in (file_fd, directory_fd, parent_fd):
            if fd >= 0:
                os.close(fd)


def install(base):
    if platform.release() != base.RELEASE or not base.PROVISIONED.is_file():
        raise ValueError('accepted-running-kernel-and-provisioning-required')
    if not NEW_BOOT_SHA256 or len(NEW_BOOT_SHA256) != 64:
        raise ValueError('reviewed-new-boot-pin-required')
    for path in (STATE, ROLLBACK):
        base.absent(path)
        base.trusted_parent(path.parent)
    base.absent(EXTERNAL)
    base.private_directory(INPUT)
    boot = base.read_file(INPUT / 'candidate-boot.img', base.CAPACITY, private=True)
    if base.sha(boot) != NEW_BOOT_SHA256 or NEW_BOOT_SHA256 == base.BOOT_SHA:
        raise ValueError('exact-distinct-public-boot-required')
    base.run('/usr/bin/python3', '-I', '-B', '/usr/local/libexec/steve-backup-storage-guard.py')
    stock = base.recovery_original()
    expected = previous_boot(base, stock)
    verify_modules(base)
    fd = base.device()
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        working = base.read_exact(fd, base.CAPACITY)
        if base.sha(working) != expected or base.sha(working[:WORKING_BOOT_BYTES]) != base.BOOT_SHA:
            raise ValueError('working-boot-no-longer-matches-accepted-trial')
        if working[WORKING_BOOT_BYTES:] != stock[WORKING_BOOT_BYTES:]:
            raise ValueError('accepted-boot-trailer-changed')
        with external_copy(base, working) as verify_external_names:
            STATE.mkdir(mode=0o700)
            base.private_directory(STATE)
            base.sync_directory(STATE.parent)
            base.atomic(STATE / 'working-boot.img', working)
            if base.read_file(STATE / 'working-boot.img', base.CAPACITY, private=True) != working:
                raise ValueError('working-kernel-recovery-copy-failed')
            code = base.read_file(Path(__file__).resolve(), 128 * 1024)
            with ROLLBACK.open('xb') as stream:
                stream.write(code)
                stream.flush()
                os.fchmod(stream.fileno(), 0o644)
                os.fsync(stream.fileno())
            base.sync_directory(ROLLBACK.parent)
            verify_external_names()
            base.BootTransaction(fd, working, STATE / 'private-journal.json').apply(boot)
            report(base, 'proc-kernel-installed-normal-reboot-pending',
                   bootReadbackVerified=True, workingKernelRecoveryCopiesVerified=True,
                   originalRecoveryRetained=True, testedModulesVerified=True)
    finally:
        os.close(fd)


def restore(base, manual=False):
    if not STATE.exists():
        return
    base.private_directory(STATE)
    journal = STATE / 'private-journal.json'
    if not journal.exists():
        return
    record = json.loads(base.read_file(journal, 16384, private=True))
    if record.get('schema') != 1 or record.get('phase') not in ('prepared', 'committed', 'restoring-original', 'restored-original'):
        raise ValueError('private-proc-kernel-journal-invalid')
    if not manual and record.get('phase') in ('committed', 'restored-original'):
        return
    working = base.read_file(STATE / 'working-boot.img', base.CAPACITY, private=True)
    if len(working) != base.CAPACITY or base.sha(working) != record.get('originalSha256'):
        raise ValueError('retained-working-kernel-copy-invalid')
    fd = base.device()
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        base.BootTransaction(fd, working, journal).restore()
    finally:
        os.close(fd)
    report(base, 'working-kernel-restored-normal-reboot-pending', bootReadbackVerified=True)


def main():
    if os.geteuid() != 0:
        raise PermissionError('owner-terminal-root-authentication-required')
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(InterruptedError('bounded-proc-kernel-trial-interrupted')))
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('install', 'recover', 'restore-working'))
    action = parser.parse_args().action
    base = load_base()
    lock_parent = INPUT if action == 'install' else STATE
    if action != 'install' and not STATE.exists():
        raise SystemExit(0)
    base.private_directory(lock_parent)
    lock_fd = os.open(lock_parent / 'operation.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if action == 'install':
            install(base)
        else:
            restore(base, manual=action == 'restore-working')


if __name__ == '__main__':
    main()
