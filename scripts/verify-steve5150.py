#!/usr/bin/env python3
"""Read-only persistent-service verification; run as sonic after Dave's install."""
import hashlib
import json
import os
import platform
from pathlib import Path
import pwd
import runpy
import sqlite3
import subprocess
import time

ROOT = Path('/srv/frameos/steve5150')
STATE = Path('/srv/frameos/state/steve5150')


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def settled_process(unit, timeout=25):
    """Type=simple becomes active before systemd's child finishes privilege setup."""
    deadline = time.monotonic() + timeout
    last = 'No process inspected'
    while time.monotonic() < deadline:
        pid = output('systemctl', 'show', unit, '-p', 'MainPID', '--value')
        if pid != '0':
            try:
                status = dict(line.split(':', 1) for line in Path('/proc', pid, 'status').read_text().splitlines() if ':' in line)
                last = {key: status.get(key, '').strip() for key in ('Name', 'State', 'Uid', 'CapEff', 'NoNewPrivs')}
                uids = [int(value) for value in status['Uid'].split()]
                correct = (len(uids) == 4 and all(value == os.getuid() for value in uids)
                           and all(int(status[key].strip(), 16) == 0 for key in ('CapEff', 'CapBnd', 'CapAmb'))
                           and no_new_privs_status(status))
                if correct and output('systemctl', 'show', unit, '-p', 'MainPID', '--value') == pid:
                    time.sleep(0.25)
                    if output('systemctl', 'show', unit, '-p', 'MainPID', '--value') == pid:
                        return pid
            except (OSError, KeyError, ValueError) as error:
                last = repr(error)
        time.sleep(0.25)
    raise AssertionError(f'{unit} did not settle as sonic with zero capabilities and NoNewPrivs=1: {last}')


def no_new_privs_status(status):
    if 'NoNewPrivs' in status:
        return status['NoNewPrivs'].strip() == '1'
    # Linux 4.10 added this proc field. On Steve 4.9, require the separate
    # systemd property check below and state the direct-observation limitation.
    version = tuple(int(part) for part in platform.release().split('.')[:2])
    return version < (4, 10) and 'NoNewPrivs:' not in Path('/proc/self/status').read_text()


def main():
    assert pwd.getpwuid(os.getuid()).pw_name == 'sonic'
    report = json.loads((ROOT / 'STAGED.json').read_text())
    ca = STATE / 'caddy-data/caddy/pki/authorities/local/root.crt'
    assert hashlib.sha256(ca.read_bytes()).hexdigest() == report['ca_sha256'], 'CA changed'
    for unit, digest in report['unit_sha256'].items():
        stable_pid = settled_process(unit)
        installed = Path('/etc/systemd/system') / unit
        assert installed.stat().st_uid == 0 and installed.stat().st_mode & 0o022 == 0
        assert hashlib.sha256(installed.read_bytes()).hexdigest() == digest, 'Installed unit differs'
        assert output('systemctl', 'is-enabled', unit) == 'enabled'
        assert output('systemctl', 'is-active', unit) == 'active'
        properties = output('systemctl', 'show', unit, '-p', 'User', '-p', 'Group', '-p', 'MainPID', '-p', 'NoNewPrivileges', '-p', 'ProtectSystem', '-p', 'ProtectHome', '-p', 'PrivateTmp', '-p', 'PrivateDevices', '-p', 'CapabilityBoundingSet', '-p', 'AmbientCapabilities', '-p', 'ReadWritePaths', '-p', 'InaccessiblePaths', '-p', 'MemoryMax', '-p', 'TasksMax')
        print(unit + '\n' + properties)
        props = dict(line.split('=', 1) for line in properties.splitlines())
        assert props['User'] == props['Group'] == 'sonic'
        assert props['NoNewPrivileges'] == props['PrivateTmp'] == props['PrivateDevices'] == 'yes'
        assert props['ProtectSystem'] == 'strict' and props['ProtectHome'] == 'yes'
        assert props['CapabilityBoundingSet'] == props['AmbientCapabilities'] == ''
        assert props['MainPID'] == stable_pid, f'{unit} restarted during verification'
        status = dict(line.split(':', 1) for line in Path('/proc', stable_pid, 'status').read_text().splitlines() if ':' in line)
        assert all(int(uid) == os.getuid() for uid in status['Uid'].split()), status['Uid']
        assert all(int(status[key].strip(), 16) == 0 for key in ('CapEff', 'CapBnd', 'CapAmb'))
        assert no_new_privs_status(status)
        if 'NoNewPrivs' not in status:
            print(f'{unit}: Linux {platform.release()} omits the NoNewPrivs proc field; systemd NoNewPrivileges=yes verified, process bit cannot be read directly.')
    base = ['curl', '-sS', '--noproxy', '*', '--max-time', '10', '--cacert', str(ca), '--resolve', 'steve.local:5150:127.0.0.1']
    for _ in range(30):
        result = subprocess.run(base + ['-f', 'https://steve.local:5150/healthz'], capture_output=True, text=True)
        if result.returncode == 0:
            break
        time.sleep(0.5)
    assert result.returncode == 0 and json.loads(result.stdout) == {'ok': True, 'service': 'steve-5150'}
    page = output(*base, '-f', '-i', 'https://steve.local:5150/')
    assert 'Steve Photo Uploader' in page
    assert 'strict-transport-security:' not in page.lower()
    assert 'content-security-policy:' in page.lower() and 'cache-control: no-store' in page.lower()
    # Authentication gate checked without posting files or creating enrollment state.
    me = output(*base, '-w', '\n%{http_code}', 'https://steve.local:5150/api/me')
    assert me.endswith('\n200') and json.loads(me.rsplit('\n', 1)[0]) == {'authenticated': False}, me
    devices = output(*base, '-w', '\n%{http_code}', 'https://steve.local:5150/api/devices')
    assert devices.endswith('\n401'), devices
    assert json.loads(output(*base, '-f', 'https://steve.local:5150/api/pairing/status'))['pairing'] is False
    with sqlite3.connect(f'file:{STATE}/app/steve5150.sqlite3?mode=ro', uri=True) as db:
        assert db.execute('SELECT count(*) FROM pairing WHERE token_hash IS NOT NULL AND used_at IS NULL AND expires_at > ?', (int(time.time()),)).fetchone()[0] == 0
    listeners = output('ss', '-H', '-ltn')
    app_listeners = [line.split()[3] for line in listeners.splitlines() if line.split()[3].endswith(':5151')]
    assert app_listeners == ['127.0.0.1:5151'], app_listeners
    print(listeners)
    assert output('systemctl', 'is-active', 'frameos.service') == 'active'
    # PIDs legitimately change after reboot or an intentional FrameOS restart.
    # Compare the stable service properties instead of pinning MainPID.
    current_frameos = dict(
        line.split('=', 1)
        for line in output(
            'systemctl', 'show', 'frameos.service',
            '-p', 'ActiveState', '-p', 'User', '-p', 'MainPID'
        ).splitlines()
        if '=' in line
    )
    preserved_frameos = dict(
        line.split('=', 1)
        for line in report['preserved']['frameos'].splitlines()
        if '=' in line
    )
    for key in ('ActiveState', 'User'):
        assert current_frameos.get(key) == preserved_frameos.get(key), (
            f'FrameOS stable property changed: {key} '
            f'{preserved_frameos.get(key)!r} -> {current_frameos.get(key)!r}'
        )
    frame_pid = current_frameos.get('MainPID', '0')
    assert frame_pid != '0', 'FrameOS has no running process'
    assert Path('/proc', frame_pid, 'exe').resolve() == Path('/srv/frameos/current/frameos').resolve(), (
        'FrameOS running executable does not match current release'
    )
    assert str(Path('/srv/frameos/current').resolve(strict=True)) == report['preserved']['release']
    assert output('systemctl', 'cat', 'frameos.service') == report['preserved']['unit']
    # /srv/assets is intentionally mutable: successful 5150 uploads change it.
    # Verify the directory remains present and writable rather than requiring
    # the photo-library hash captured during first installation.
    assets = Path('/srv/assets')
    assert assets.is_dir() and os.access(assets, os.W_OK | os.X_OK), 'Asset library unavailable'
    frame = subprocess.run(['curl', '-sS', '--noproxy', '*', '--max-time', '10', '-o', '/dev/null', '-w', '%{http_code}', 'http://127.0.0.1:8787/'], capture_output=True, text=True)
    assert frame.returncode == 0 and frame.stdout in ('200', '301', '302', '303', '307', '308', '401', '403')
    print('PASS: persistent services enabled/active after reboot, HTTPS verified, original CA retained, runtime privileges checked, enrollment closed, stable FrameOS release/unit retained, and mutable photo library available.')


if __name__ == '__main__':
    main()

