#!/usr/bin/env python3
"""Remove factory identity/access from the isolated PUBLIC donor copy.

This is an image-build stage, not a live-device installer or a complete provisioner.
Refuses every root except the disposable builder's dedicated output block device.
"""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess

ROOT = Path('/mnt/candidate')

def output(*args):
    return subprocess.check_output(args, text=True).strip()

def path(relative):
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or '..' in parts:
        raise ValueError('Invalid relative image path')
    current = ROOT
    for part in parts[:-1]:
        current /= part
        if current.is_symlink():
            raise RuntimeError('Refusing symlink ancestor')
        if not current.exists():
            raise RuntimeError('Missing image ancestor')
    return ROOT.joinpath(*parts)

def remove(relative):
    target = path(relative)
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)

def write(relative, contents, mode=0o644):
    target = path(relative)
    if target.is_symlink():
        raise RuntimeError('Refusing output symlink')
    if target.exists() and (not target.is_file() or target.stat().st_nlink != 1):
        raise RuntimeError('Unsafe output inode')
    target.write_text(contents)
    target.chmod(mode)

def main():
    if os.geteuid() != 0 or socket.gethostname() != 'steve-image-build':
        raise RuntimeError('Disposable build VM only')
    if ROOT.is_symlink() or output('findmnt', '-nro', 'SOURCE', str(ROOT)) != '/dev/vdc':
        raise RuntimeError('Wrong output mount')
    if output('blockdev', '--getsize64', '/dev/vdc') != '4294967296':
        raise RuntimeError('Wrong output size')
    if output('blockdev', '--getro', '/dev/vdb') != '1':
        raise RuntimeError('Public donor must remain read-only')
    if output('findmnt', '-nro', 'SOURCE', '/') == '/dev/vdc':
        raise RuntimeError('Refusing active root')
    receipt = path('etc/steve-public-clean-stage.json')
    if receipt.exists():
        raise RuntimeError('Stage already applied; inspect instead of repeating')
    accounts = {row.split(':')[0]: row.split(':') for row in path('etc/passwd').read_text().splitlines()}
    if accounts.get('sonic', [])[2:4] != ['1000', '1000']:
        raise RuntimeError('Unexpected factory service-account identity')

    # Remove copied factory account state, never retain a default password hash.
    for name in ('shadow', 'gshadow'):
        target = path('etc/' + name)
        rows = []
        for line in target.read_text().splitlines():
            fields = line.split(':')
            if len(fields) < 2:
                raise RuntimeError('Malformed factory account database')
            fields[1] = '!'
            rows.append(':'.join(fields))
        write('etc/' + name, '\n'.join(rows) + '\n', 0o640)
        remove('etc/' + name + '-')
    for base in ('home', 'root', 'tmp', 'var/tmp', 'var/log'):
        directory = path(base)
        if directory.is_symlink() or not directory.is_dir():
            raise RuntimeError('Unexpected factory directory')
        for child in directory.iterdir():
            remove(str(child.relative_to(ROOT)))
    sonic = path('home/sonic')
    sonic.mkdir(mode=0o700)
    os.chown(sonic, 1000, 1000)
    for pattern in ('etc/ssh/ssh_host_*', 'etc/NetworkManager/system-connections/*',
                    'var/lib/dhcp/*', 'var/lib/NetworkManager/*lease*'):
        for target in ROOT.glob(pattern):
            remove(str(target.relative_to(ROOT)))
    for relative in ('var/lib/systemd/random-seed', 'var/lib/dbus/machine-id',
                     'var/lib/tailscale', 'var/lib/cloud', 'etc/ssh/ssh_known_hosts'):
        remove(relative)
    write('etc/machine-id', '')
    write('etc/hostname', 'steve\n')
    write('etc/hosts', '127.0.0.1 localhost\n127.0.1.1 steve.local steve\n::1 localhost ip6-localhost ip6-loopback\n')
    write('etc/fstab', 'PARTLABEL="rootfs" / ext4 noatime,lazytime,rw,errors=remount-ro 0 1\n')
    write('etc/ssh/sshd_config.d/00-steve-image.conf',
          'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n'
          'PubkeyAuthentication yes\nAllowUsers sonic\nX11Forwarding no\n')

    disabled = ('KlipperScreen', 'klipper', 'moonraker', 'crowsnest', 'nginx',
                'display-sleep', 'ssh', 'sshd')
    for name in disabled:
        # Offline systemctl --root never starts/stops anything in the builder.
        subprocess.run(['systemctl', '--root', str(ROOT), 'disable', name + '.service'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        target = path('etc/systemd/system/' + name + '.service')
        if target.exists() or target.is_symlink():
            remove(str(target.relative_to(ROOT)))
        target.symlink_to('/dev/null')
    write('etc/steve-public-clean-stage.json', json.dumps({
        'schema': 1, 'input': 'verified-public-base-copy',
        'factoryAccountHashesRemoved': True, 'factorySshKeysRemoved': True,
        'sshMaskedPendingProvisioning': True, 'unusedServicesMasked': list(disabled),
        'provisioningImplemented': False, 'releaseReady': False,
    }, indent=2) + '\n')
    subprocess.run(['sync', '-f', str(ROOT)], check=True)
    print('PUBLIC_FACTORY_IDENTITY_REMOVAL_COMPLETE_NOT_RELEASE_READY')

if __name__ == '__main__':
    main()
