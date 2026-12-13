"""Ordinary-user procfs regression: simultaneous clone versus sequential unshare.

Only disposable child namespaces and a temporary empty mountpoint are used.
No host mount, network, device, service or privilege changes are performed.
"""
import ctypes
import errno
import json
import os
import pathlib
import platform
import subprocess
import sys
import tempfile

USER = 0x10000000
PID = 0x20000000
MNT = 0x00020000
libc = ctypes.CDLL(None, use_errno=True)


def checked(value):
    if value == -1:
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number))
    return value


def map_user(pid, uid, gid):
    base = pathlib.Path('/proc') / str(pid)
    (base / 'setgroups').write_text('deny')
    (base / 'uid_map').write_text(f'{uid} {uid} 1\n')
    (base / 'gid_map').write_text(f'{gid} {gid} 1\n')


def mounted_result(target, original_user, original_pid):
    checked(libc.mount(None, b'/', None, (1 << 18) | (1 << 14), None))
    result = libc.mount(b'proc', os.fsencode(target), b'proc', 2 | 4 | 8, None)
    number = ctypes.get_errno() if result == -1 else 0
    user_changed = os.readlink('/proc/self/ns/user') != original_user
    pid_changed = os.readlink('/proc/self/ns/pid') != original_pid
    visible = []
    if result == 0:
        visible = sorted(int(p.name) for p in pathlib.Path(target).iterdir()
                         if p.name.isdigit())
        checked(libc.umount2(os.fsencode(target), 2))
    return {'mountErrno': number, 'mountError': errno.errorcode.get(number),
            'userNamespaceChanged': user_changed,
            'pidNamespaceChanged': pid_changed,
            'pidInNamespace': os.getpid(), 'visiblePids': visible}


def worker(mode):
    if os.getuid() == 0 or mode not in ('simultaneous', 'sequential'):
        raise RuntimeError('ordinary-user-known-mode-required')
    uid, gid = os.getuid(), os.getgid()
    old_user = os.readlink('/proc/self/ns/user')
    old_pid = os.readlink('/proc/self/ns/pid')
    with tempfile.TemporaryDirectory(prefix='steve-public-proc-probe-') as target:
        ready_r, ready_w = os.pipe()
        result_r, result_w = os.pipe()
        if mode == 'sequential':
            checked(libc.unshare(USER))
            map_user(os.getpid(), uid, gid)
            checked(libc.unshare(MNT | PID))
            child = os.fork()
        else:
            syscall = {'aarch64': 220, 'x86_64': 56}.get(platform.machine())
            if syscall is None:
                raise RuntimeError('unsupported-syscall-architecture')
            child = checked(libc.syscall(syscall, USER | MNT | PID | 17, 0, 0, 0, 0))
        if child == 0:
            os.close(ready_w)
            os.close(result_r)
            try:
                if os.read(ready_r, 1) != b'1':
                    os._exit(2)
                result = mounted_result(target, old_user, old_pid)
                os.write(result_w, json.dumps(result).encode())
                os._exit(0)
            except BaseException as exc:
                os.write(result_w, json.dumps({'errorType': type(exc).__name__,
                                             'errno': getattr(exc, 'errno', None)}).encode())
                os._exit(1)
        os.close(ready_r)
        os.close(result_w)
        try:
            if mode == 'simultaneous':
                map_user(child, uid, gid)
            os.write(ready_w, b'1')
        finally:
            os.close(ready_w)
        data = os.read(result_r, 4096)
        os.close(result_r)
        _, status = os.waitpid(child, 0)
        if status or not data:
            raise RuntimeError('isolated-child-failed:' + data.decode())
        print(data.decode())


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--worker':
        worker(sys.argv[2])
    else:
        results = {}
        for mode in ('simultaneous', 'sequential'):
            child = subprocess.run([sys.executable, __file__, '--worker', mode],
                                   capture_output=True, text=True, timeout=15, check=True)
            results[mode] = json.loads(child.stdout)
        passed = all(r['mountErrno'] == 0 and r['pidInNamespace'] == 1
                     and r['userNamespaceChanged'] and r['pidNamespaceChanged']
                     and r['visiblePids'] == [1] for r in results.values())
        print(json.dumps({'machine': platform.machine(), 'results': results,
                          'bothCreationOrdersPass': passed}, sort_keys=True))
        if '--require-pass' in sys.argv and not passed:
            raise SystemExit(1)
