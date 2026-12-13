"""Public, pinned terminal assets shared by the OS stage and live user install."""
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import tarfile


def artifacts(source):
    base = Path(source) / 'terminal'
    archive = (base / 'ble-pinned.tar.xz').read_bytes()
    vendor = json.loads((base / 'vendor.json').read_text())
    if hashlib.sha256(archive).hexdigest() != vendor['sha256']:
        raise ValueError('terminal-vendor-digest-mismatch')
    result = {}
    for name in ('init.bash', 'highlight.py', 'vendor.json'):
        result['usr/share/steve-terminal/' + name] = (base / name).read_bytes()
    total = 0
    with tarfile.open(fileobj=io.BytesIO(archive), mode='r:xz') as tar:
        for member in tar:
            parts = PurePosixPath(member.name).parts
            if (not parts or parts[0] != 'ble-nightly' or '..' in parts
                    or '\\' in member.name or member.name.startswith('/')):
                raise ValueError('unsafe-terminal-vendor-path')
            if member.isdir():
                continue
            if not member.isfile() or len(parts) < 2:
                raise ValueError('unsafe-terminal-vendor-entry')
            total += member.size
            if total > 16 * 1024 * 1024 or member.size > 4 * 1024 * 1024:
                raise ValueError('terminal-vendor-too-large')
            # Optional third-party integrations are not part of this appliance.
            # Keep core, lazy-loaded modules, documentation and all licenses.
            if parts[1] == 'contrib':
                continue
            name = 'usr/share/steve-terminal/blesh/' + '/'.join(parts[1:])
            if name in result:
                raise ValueError('duplicate-terminal-vendor-path')
            result[name] = tar.extractfile(member).read()
    if 'usr/share/steve-terminal/blesh/ble.sh' not in result:
        raise ValueError('terminal-vendor-main-missing')
    result['etc/profile.d/steve-terminal.sh'] = (base / 'bashrc').read_bytes()
    return result
