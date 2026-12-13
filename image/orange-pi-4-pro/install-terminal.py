"""Stage pinned Caribou terminal assets without changing existing shell defaults."""
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import tarfile


def artifacts(source):
    base = Path(source)
    archive = (base / 'ble-pinned.tar.xz').read_bytes()
    vendor = json.loads((base / 'vendor.json').read_text())
    if hashlib.sha256(archive).hexdigest() != vendor['sha256']:
        raise ValueError('terminal-vendor-digest-mismatch')
    result = {}
    for name in ('init.bash', 'highlight.py', 'vendor.json'):
        result['usr/share/caribou-terminal/' + name] = (base / name).read_bytes()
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
            name = 'usr/share/caribou-terminal/blesh/' + '/'.join(parts[1:])
            if name in result:
                raise ValueError('duplicate-terminal-vendor-path')
            result[name] = tar.extractfile(member).read()
    if 'usr/share/caribou-terminal/blesh/ble.sh' not in result:
        raise ValueError('terminal-vendor-main-missing')
    return result


HOOK = b"""
# Caribou interactive terminal palette
if [ -r /usr/share/caribou-terminal/init.bash ]; then
    . /usr/share/caribou-terminal/init.bash
fi
"""


def install(root, source):
    import os
    import shutil
    from datetime import datetime, timezone

    root = Path(root)
    shell = root / 'home/steve/.bashrc'
    old = shell.read_bytes()
    if shell.is_symlink() or not shell.is_file():
        raise ValueError('Expected the Caribou owner Bash startup file')
    assets = root / 'usr/share/caribou-terminal'
    for name, data in artifacts(source).items():
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        folder = dest.parent
        while folder == assets or assets in folder.parents:
            if folder.is_symlink() or folder.stat().st_uid != 0:
                raise ValueError('Untrusted Caribou terminal directory')
            folder.chmod(0o755)
            folder = folder.parent
        dest.write_bytes(data)
        dest.chmod(0o644)
    if HOOK not in old:
        info = shell.stat()
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        backup = shell.with_name(f'.bashrc.pre-caribou-terminal-{stamp}')
        shutil.copy2(shell, backup)
        os.chown(backup, info.st_uid, info.st_gid)
        shell.write_bytes(old + HOOK)
        print('Caribou terminal backup:', backup)


if __name__ == '__main__':
    import sys
    install(Path(sys.argv[1]), Path(sys.argv[2]))
