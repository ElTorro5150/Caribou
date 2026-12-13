"""Admit recovery only after the newly provisioned owner Wi-Fi works.

No network activation, configuration rewrite, reset, or service restart. The
initial profile fingerprint is private first-boot transaction data, never an
image input. Unexpected profiles or interrupted snapshots require review.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys


def commission(root=Path('/'), *, owner=0, engine_factory=None, store_module=None):
    if os.geteuid() != owner:
        raise PermissionError('root-commissioning-required')
    if store_module is None:
        sys.path.insert(0, '/usr/local/libexec/steve-network-recovery')
        import settings_store as store_module
    store = store_module
    if engine_factory is None:
        from reset_control import Engine
        engine_factory = Engine
    state = root/'var/lib/steve-network-reset'
    store.private_dir(state, owner)
    fd = os.open(state/'lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as lock:
        import stat
        i = os.fstat(lock.fileno())
        if not stat.S_ISREG(i.st_mode) or i.st_uid != owner or i.st_nlink != 1 or stat.S_IMODE(i.st_mode) != 0o600:
            raise ValueError('private-commissioning-lock-required')
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        enrollment = json.loads(store.read_file(state/'enrollment.json', owner, private=True)[0])
        if set(enrollment) != {'schema', 'wifiUuid', 'ownerProfileSha256'} or enrollment['schema'] != 1:
            raise ValueError('firstboot-enrollment-required')
        engine = engine_factory(state=state, root=root, owner=owner,
                                status=root/'run/steve-network-reset/status.json')
        if (state/'installed').exists() or (state/'installed').is_symlink():
            if store.read_file(state/'installed', owner, private=True)[0] != b'local-network-recovery-v1\n':
                raise ValueError('unexpected-recovery-marker')
            engine.baseline()
            return 'already-commissioned'
        if not engine.ops.device('wlan0') or engine.ops.wifi_uuid() != enrollment['wifiUuid']:
            return 'waiting-for-original-owner-wifi'
        profiles = root/'etc/NetworkManager/system-connections'
        if {p.name for p in profiles.iterdir()} != {'steve-owner.nmconnection'}:
            raise ValueError('only-initial-owner-profile-required')
        data = store.read_file(profiles/'steve-owner.nmconnection', owner, private=True)[0]
        if hashlib.sha256(data).hexdigest() != enrollment['ownerProfileSha256']:
            raise ValueError('initial-owner-profile-changed')
        # A complete prior capture may have survived a stop before publication.
        # Partial snapshots are retained and refused; never delete recovery data.
        if (state/'baseline-metadata.json').exists():
            if engine.baseline()['wifiUuid'] != enrollment['wifiUuid']:
                raise ValueError('baseline-does-not-match-firstboot')
        else:
            engine.capture()
        if engine.baseline()['wifiUuid'] != enrollment['wifiUuid']:
            raise ValueError('captured-network-identity-changed')
        captured = store.validate(state/'baseline-settings', owner=owner)
        initial = captured['objects'].get('etc/NetworkManager/system-connections/steve-owner.nmconnection', {})
        if initial.get('sha256') != enrollment['ownerProfileSha256']:
            raise ValueError('captured-owner-profile-changed')
        store.atomic(state/'installed', b'local-network-recovery-v1\n')
        engine.report('ready', ready=True, baselineVerified=True)
        return 'original-owner-wifi-recovery-ready'


def main():
    try:
        print(commission())
    except Exception:
        raise SystemExit('Network recovery commissioning needs review; private data retained.') from None


if __name__ == '__main__':
    main()
