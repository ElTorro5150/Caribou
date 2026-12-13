#!/usr/bin/env python3
"""Validate bind-mount publication and stage only uploads.py; no service restart."""
import errno
import hashlib
import json
import os
from pathlib import Path
import pwd
import runpy
import subprocess
import tempfile
from steve5150.uploads import publish_upload

ROOT = Path('/srv/frameos/steve5150')
assert pwd.getpwuid(os.getuid()).pw_name == 'sonic'
os.umask(0o077)
snapshot = runpy.run_path(str(ROOT / 'reviewed/stage-steve5150.py'))['protected_snapshot']
before = snapshot()
report = json.loads((ROOT / 'STAGED.json').read_text())
assert before == report['preserved']
pid = subprocess.check_output(['systemctl','show','steve5150-app.service','-p','MainPID','--value'], text=True).strip()
namespace = Path('/proc') / pid / 'root'
assets = namespace / 'srv/assets'
staging = namespace / 'srv/frameos/state/steve5150/staging'
data = b'Steve 5150 atomic publication check; not an image.\n'
with tempfile.TemporaryDirectory(prefix='.steve5150-check-', dir=assets) as destination_dir, tempfile.TemporaryDirectory(prefix='.check-', dir=staging) as source_dir:
    source = Path(source_dir) / 'source.part'
    final = Path(destination_dir) / 'published.part'
    source.write_bytes(data)
    try:
        os.replace(source, final)
    except OSError as exc:
        assert exc.errno == errno.EXDEV, repr(exc)
        print('CONFIRMED: current service mount namespace rejects cross-mount rename with EXDEV.')
    else:
        raise AssertionError('Expected separate service mount boundary')
    publish_upload(source, final, byte_count=len(data), min_free_bytes=0)
    assert final.read_bytes() == data
    assert sorted(p.name for p in Path(destination_dir).iterdir()) == ['published.part']
    print('PASS: patched publication succeeds through actual service mounts; non-image test files cleaned.')
assert snapshot() == before
source_file = Path('steve5150/uploads.py')
target = ROOT / 'app/steve5150/uploads.py'
assert not target.is_symlink() and target.is_file()
old = target.read_bytes()
new = source_file.read_bytes()
backup = ROOT / 'reviewed/uploads.py.before-bind-mount-fix'
if backup.exists():
    assert backup.read_bytes() == old or old == new
else:
    with backup.open('xb') as handle:
        handle.write(old)
    backup.chmod(0o600)
temporary = target.with_name('uploads.py.pending')
with temporary.open('xb') as handle:
    handle.write(new)
    handle.flush()
    os.fsync(handle.fileno())
temporary.chmod(0o600)
os.replace(temporary, target)
assert target.read_bytes() == new and snapshot() == before
manifest = {'source_commit': subprocess.check_output(['git','rev-parse','HEAD'], text=True).strip(),
            'uploads_before_sha256': hashlib.sha256(backup.read_bytes()).hexdigest(),
            'uploads_after_sha256': hashlib.sha256(new).hexdigest(),
            'app_pid_before_restart': int(pid), 'restart_required': True,
            'frameos_and_original_photos_preserved': True}
(ROOT / 'UPLOAD-FIX.json').write_text(json.dumps(manifest, indent=2) + '\n')
print(json.dumps(manifest, indent=2))
print('READY: only uploads.py replaced as sonic. Dave must restart steve5150-app.service to load it.')
