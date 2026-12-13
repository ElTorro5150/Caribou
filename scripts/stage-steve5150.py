#!/usr/bin/env python3
"""First-install staging as sonic. No sudo, service installation or asset writes."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import stat
import subprocess
import tarfile
import tempfile
import time
import urllib.request

REPO = Path(__file__).resolve().parents[1]
INSTALL = Path('/srv/frameos/steve5150')
STATE = Path('/srv/frameos/state/steve5150')
ASSETS = Path('/srv/assets')
VERSION = '2.11.4'
SHA512 = 'd5a7c423853c24a799765e0e8210d5c7c22a8f56ed37a3cae2fb9f58be138853c02b4efd6b59d576e6d8c7c0d30b9c1592deeaa6a536ff69bcca23b8c1ea709c'
UNITS = ('steve5150-app.service', 'steve5150-caddy.service')


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def protected_snapshot():
    entries = []
    for root, dirs, files in os.walk(ASSETS, followlinks=False):
        # FrameOS rewrites its generated scene image on each normal slide cycle.
        cache = ASSETS / '.frameos/scene_images'
        dirs[:] = [name for name in dirs if Path(root) / name != cache]
        for name in sorted(dirs + files):
            path = Path(root) / name
            st = path.lstat()
            digest = hashlib.sha256(path.read_bytes()).hexdigest() if stat.S_ISREG(st.st_mode) else os.readlink(path) if path.is_symlink() else None
            entries.append((str(path), st.st_size, st.st_mtime_ns, st.st_mode, digest))
    return {
        'assets_content_sha256': hashlib.sha256(json.dumps(sorted(entries)).encode()).hexdigest(),
        'frameos': output('systemctl', 'show', 'frameos.service', '-p', 'MainPID', '-p', 'ActiveState', '-p', 'ExecStart', '-p', 'User'),
        'release': str(Path('/srv/frameos/current').resolve(strict=True)),
        'unit': output('systemctl', 'cat', 'frameos.service'),
    }


def private_dir(path):
    if path.is_symlink():
        raise RuntimeError(f'Refusing symlink: {path}')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.stat().st_uid != os.getuid():
        raise RuntimeError(f'Not owned by sonic: {path}')
    path.chmod(0o700)


def wait_health(url, ca=None):
    for _ in range(80):
        args = ['curl', '-fsS', '--noproxy', '*', '--max-time', '2']
        if ca:
            args += ['--cacert', str(ca), '--resolve', 'steve.local:5150:127.0.0.1']
        result = subprocess.run(args + [url], capture_output=True, text=True)
        if result.returncode == 0 and json.loads(result.stdout) == {'ok': True, 'service': 'steve-5150'}:
            return
        time.sleep(0.25)
    raise RuntimeError(f'Health check failed: {url}')


def main():
    if pwd.getpwuid(os.getuid()).pw_name != 'sonic' or output('uname', '-m') != 'aarch64':
        raise RuntimeError('Run only as sonic on Steve ARM64')
    os.umask(0o077)
    with open('/srv/frameos/.steve5150-stage.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for unit in UNITS:
            if output('systemctl', 'show', unit, '-p', 'LoadState', '--value') != 'not-found':
                raise RuntimeError(f'{unit} already exists; this is a first-install stager')
            for base in ('/etc/systemd/system', '/run/systemd/system', '/lib/systemd/system'):
                if os.path.lexists(f'{base}/{unit}'):
                    raise RuntimeError(f'Existing unit path: {base}/{unit}')
        if output('systemctl', 'is-active', 'frameos.service') != 'active':
            raise RuntimeError('FrameOS must already be healthy')
        if output('systemctl', 'show', 'frameos.service', '-p', 'User', '--value') != 'sonic':
            raise RuntimeError('FrameOS account needs review before private-mode uploads')
        run('getent', 'hosts', 'steve.local')
        listeners = output('ss', '-H', '-ltnu')
        for line in listeners.splitlines():
            if line.split()[4].rsplit(':', 1)[-1] in ('5150', '5151'):
                raise RuntimeError('5150/5151 must be unused before staging')
        if not ASSETS.is_dir() or not os.access(ASSETS, os.W_OK | os.X_OK):
            raise RuntimeError('Existing assets directory must be accessible without changing permissions')
        before = protected_snapshot()
        previous = {}
        for manifest in (INSTALL / 'STAGED.json', INSTALL / 'STAGED.previous.json'):
            if manifest.is_file() and not manifest.is_symlink():
                previous = json.loads(manifest.read_text())
                break
        for path in (INSTALL, INSTALL / 'app', INSTALL / 'bin', INSTALL / 'reviewed', STATE,
                     STATE / 'app', STATE / 'staging', STATE / 'caddy-data', STATE / 'caddy-config'):
            private_dir(path)
        if (STATE / 'staging').stat().st_dev != ASSETS.stat().st_dev:
            raise RuntimeError('Upload staging and /srv/assets are on different filesystems')
        for name in ('Caddyfile', 'config.env.example', *UNITS):
            target = INSTALL / ('config.env' if name == 'config.env.example' else 'Caddyfile' if name == 'Caddyfile' else f'reviewed/{name}')
            if target.is_symlink():
                raise RuntimeError(f'Refusing symlink: {target}')
            content = (REPO / 'deploy/steve5150' / name).read_bytes()
            if target.exists() and target.read_bytes() != content:
                known_unit = previous.get('unit_sha256', {}).get(name)
                if name not in UNITS or hashlib.sha256(target.read_bytes()).hexdigest() != known_unit:
                    raise RuntimeError(f'Existing configuration differs; review before replacing: {target}')
            marker = INSTALL / 'STAGED.json'
            if marker.exists():
                marker.replace(INSTALL / 'STAGED.previous.json')
            target.write_bytes(content)
            target.chmod(0o600)
        app_path = INSTALL / 'app/steve5150'
        if app_path.is_symlink():
            raise RuntimeError('Refusing app symlink')
        shutil.copytree(REPO / 'steve5150', app_path, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        for name in ('stage-steve5150.py', 'verify-steve5150.py'):
            verifier = INSTALL / 'reviewed' / name
            if verifier.is_symlink():
                raise RuntimeError('Refusing review script symlink')
            verifier.write_bytes((REPO / 'scripts' / name).read_bytes())
            verifier.chmod(0o600)
        venv = INSTALL / 'venv'
        if venv.is_symlink():
            raise RuntimeError('Refusing venv symlink')
        run('python3', '-m', 'venv', str(venv))
        python = str(venv / 'bin/python')
        run(python, '-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '-r', str(app_path / 'requirements.txt'))
        run(python, '-m', 'pip', 'check')
        run(python, '-m', 'unittest', 'discover', '-s', 'steve5150/tests', '-v', cwd=REPO,
            env={**os.environ, 'PYTHONPATH': str(REPO), 'PYTHONDONTWRITEBYTECODE': '1'})
        with tempfile.TemporaryDirectory(prefix='steve5150-') as temporary:
            tmp = Path(temporary)
            archive = tmp / 'caddy.tar.gz'
            urllib.request.urlretrieve(f'https://github.com/caddyserver/caddy/releases/download/v{VERSION}/caddy_{VERSION}_linux_arm64.tar.gz', archive)
            if hashlib.sha512(archive.read_bytes()).hexdigest() != SHA512:
                raise RuntimeError('Caddy archive checksum mismatch')
            binary = INSTALL / 'bin/caddy'
            if binary.is_symlink():
                raise RuntimeError('Refusing Caddy symlink')
            with tarfile.open(archive) as bundle:
                member = bundle.getmember('caddy')
                if not member.isfile():
                    raise RuntimeError('Invalid Caddy archive member')
                with bundle.extractfile(member) as source, binary.open('wb') as target:
                    shutil.copyfileobj(source, target)
            binary.chmod(0o700)
            run(str(binary), 'version')
            run('systemd-analyze', 'verify', *(str(INSTALL / 'reviewed' / u) for u in UNITS))
            env = {**os.environ, 'PYTHONPATH': str(INSTALL / 'app'), 'PYTHONDONTWRITEBYTECODE': '1',
                   'XDG_DATA_HOME': str(STATE / 'caddy-data'), 'XDG_CONFIG_HOME': str(STATE / 'caddy-config')}
            for line in (INSTALL / 'config.env').read_text().splitlines():
                if not line.strip() or line.lstrip().startswith('#'):
                    continue
                key, value = line.split('=', 1)
                env[key] = value
            # The production config is staged, but smoke tests never write into real assets or app DB.
            env.update(STEVE5150_DB=str(tmp / 'smoke.sqlite3'), STEVE5150_ASSETS=str(tmp / 'assets'), STEVE5150_STAGING=str(tmp / 'staging'))
            run(str(binary), 'validate', '--config', str(INSTALL / 'Caddyfile'), '--adapter', 'caddyfile', env=env)
            processes = []
            try:
                with (tmp / 'app.log').open('w') as app_log, (tmp / 'caddy.log').open('w') as caddy_log:
                    app = subprocess.Popen([str(venv / 'bin/gunicorn'), '--no-control-socket', '--workers', '1', '--threads', '2', '--timeout', '180', '--bind', '127.0.0.1:5151', 'steve5150.wsgi:app'], cwd=INSTALL / 'app', env=env, stdout=app_log, stderr=app_log)
                    processes.append(app)
                    wait_health('http://127.0.0.1:5151/healthz')
                    ca = STATE / 'caddy-data/caddy/pki/authorities/local/root.crt'
                    for attempt in range(2):
                        caddy = subprocess.Popen([str(binary), 'run', '--config', str(INSTALL / 'Caddyfile'), '--adapter', 'caddyfile'], env=env, stdout=caddy_log, stderr=caddy_log)
                        processes.append(caddy)
                        wait_health('https://steve.local:5150/healthz', ca)
                        run('curl', '-fsS', '--noproxy', '*', '--cacert', str(ca), '--resolve', 'steve.local:5150:127.0.0.1', '-o', str(tmp / 'page.html'), 'https://steve.local:5150/')
                        assert 'Steve Photo Uploader' in (tmp / 'page.html').read_text()
                        headers = output('curl', '-fsSI', '--noproxy', '*', '--cacert', str(ca), '--resolve', 'steve.local:5150:127.0.0.1', 'https://steve.local:5150/')
                        assert 'strict-transport-security:' not in headers.lower()
                        assert 'content-security-policy:' in headers.lower()
                        fingerprint = hashlib.sha256(ca.read_bytes()).hexdigest()
                        if attempt:
                            assert fingerprint == first_fingerprint, 'CA changed after restart'
                        first_fingerprint = fingerprint
                        caddy.terminate()
                        caddy.wait(timeout=15)
                    report = {'source_commit': output('git', '-C', str(REPO), 'rev-parse', 'HEAD'),
                              'caddy_version': VERSION, 'ca_sha256': fingerprint, 'preserved': before,
                              'unit_sha256': {u: hashlib.sha256((INSTALL / 'reviewed' / u).read_bytes()).hexdigest() for u in UNITS}}
            finally:
                for process in reversed(processes):
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                for log in ('app.log', 'caddy.log'):
                    if (tmp / log).exists():
                        print((tmp / log).read_text())
        after = protected_snapshot()
        if after != before:
            print(json.dumps({'preservation_before': before, 'preservation_after': after}, indent=2))
            raise RuntimeError('FrameOS or assets metadata changed during staging; review before proceeding')
        (INSTALL / 'STAGED.json').write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(report, indent=2))
        print('PASS: sonic staging, tests, unit syntax and HTTPS smoke/restart. Persistent services NOT installed.')


if __name__ == '__main__':
    main()

