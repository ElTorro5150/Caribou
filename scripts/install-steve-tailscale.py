"""Install reviewed signed packages; start only an unenrolled userspace daemon."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

SOURCE = Path('/mnt/frameos/experiments/ssmp-polish-20261020/tailscale-install')
FILES = {
    'iptables_1.8.9-2_arm64.deb': '5cb1974950a07f89c2d61a20e62d2dbcd882acb6d522d36ad3c690f6f5d3c643',
    'libip6tc2_1.8.9-2_arm64.deb': 'f921206811bbda3dfa03995142ee704fd13f2bb07291ed418bd41fbea3a1d8cc',
    'tailscale_1.104.2_arm64.deb': 'a093315c34ac7ee1a898b4f2eef4f117f860136dfb8dfbb92a02ca8f7f27c36e',
    'tailscale-archive-keyring.gpg': '3e03dacf222698c60b8e2f990b809ca1b3e104de127767864284e6c228f1fb39',
    'tailscale.list': '963b28f9ca2fe54ad204b16fd70220e071e683984252908ca95480e30d3a15e9',
}
ALLOWED = {'libip6tc2', 'iptables', 'tailscale'}
KEY = Path('/usr/share/keyrings/tailscale-archive-keyring.gpg')
REPO = Path('/etc/apt/sources.list.d/tailscale.list')
DROP = Path('/etc/systemd/system/tailscaled.service.d/90-steve-userspace.conf')
UNIT_OVERRIDE = '''[Service]
ExecStart=
ExecStart=/usr/sbin/tailscaled --state=/var/lib/tailscale/tailscaled.state --socket=/run/tailscale/tailscaled.sock --port=41641 --tun=userspace-networking
ExecStopPost=
'''


def run(args, timeout=60):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, 'LC_ALL': 'C', 'DEBIAN_FRONTEND': 'noninteractive', 'NEEDRESTART_MODE': 'l'})


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def validate_plan(output):
    changes = []
    for line in output.splitlines():
        require(not line.startswith('Remv '), 'package_removal_refused')
        if line.startswith('Inst '):
            # An existing version appears in square brackets for upgrades.
            require('[' not in line.split('(', 1)[0], 'package_upgrade_refused')
            changes.append(line.split()[1])
    require(set(changes) == ALLOWED and len(changes) == 3, 'unexpected_package_plan')


def checked_material():
    data = {}
    for name, expected in FILES.items():
        fd = os.open(SOURCE / name, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as source:
            require(stat.S_ISREG(os.fstat(source.fileno()).st_mode), 'nonregular_install_material')
            value = source.read(50*1024*1024)
        require(hashlib.sha256(value).hexdigest() == expected, 'install_material_checksum_failed')
        data[name] = value
    return data


def install_command(folder):
    # Dependencies first; these are the exact signed/hash-checked local files.
    names = ['libip6tc2_1.8.9-2_arm64.deb', 'iptables_1.8.9-2_arm64.deb', 'tailscale_1.104.2_arm64.deb']
    return ['dpkg', '--install', *[str(folder / name) for name in names]]


def retain_install_result(result):
    path = Path('/run/steve-tailscale-install.log')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(result.stdout + '\n' + result.stderr)
        out.flush();os.fsync(out.fileno())
    if result.returncode:
        print('Package installer exit:', result.returncode)
        for line in (result.stdout + '\n' + result.stderr).splitlines():
            if any(word in line.lower() for word in ['error', 'failed', 'dependency problems', 'no space left', 'permission denied']):
                line = re.sub(r'https?://\S+', '<repository-url>', line)
                line = re.sub(r'/(?:[^\s,:;]+)', '<path>', line)
                print('Package diagnostic:', line[:400])


def main(check=False):
    require(run(['dpkg', '--print-architecture']).stdout.strip() == 'arm64', 'wrong_architecture')
    require(not shutil.which('tailscale'), 'tailscale_already_installed')
    require(all(not p.exists() and not p.is_symlink() for p in (KEY, REPO, DROP)), 'existing_configuration_refused')
    audit = run(['dpkg', '--audit'])
    require(audit.returncode == 0 and not audit.stdout.strip() and not audit.stderr.strip(), 'package_database_needs_review')
    data = checked_material()
    if check:
        files = [str(SOURCE / name) for name in FILES if name.endswith('.deb')]
        result = run(['apt-get', '--simulate', '--no-download', '--no-install-recommends', '--no-upgrade', '--no-remove', 'install', *files])
        require(result.returncode == 0, 'package_simulation_failed')
        validate_plan(result.stdout)
        print('PASS: staged package hashes and three-new-package/no-upgrade plan verified; no system changes')
        return
    require(os.geteuid() == 0, 'owner_sudo_required')
    masked = False
    # Root-private copies are checked again after copying, before any package or
    # service operation. The daemon is kept stopped until the userspace override exists.
    with tempfile.TemporaryDirectory(prefix='steve-tailscale-', dir='/run') as temp:
        folder = Path(temp)
        for name, value in data.items():
            file = folder / name
            file.write_bytes(value)
            file.chmod(0o600)
            require(hashlib.sha256(file.read_bytes()).hexdigest() == FILES[name], 'private_copy_checksum_failed')
        packages = [str(folder/name) for name in FILES if name.endswith('.deb')]
        args = ['apt-get', '--no-download', '--no-install-recommends', '--no-upgrade', '--no-remove']
        result = run([*args, '--simulate', 'install', *packages])
        require(result.returncode == 0, 'root_package_simulation_failed')
        validate_plan(result.stdout)
        try:
            require(run(['systemctl', 'mask', '--runtime', 'tailscaled.service']).returncode == 0, 'daemon_start_guard_failed')
            masked = True
            result = run(install_command(folder), timeout=180)
            retain_install_result(result)
            require(result.returncode == 0, 'package_install_failed')
            audit = run(['dpkg', '--audit'])
            require(audit.returncode == 0 and not audit.stdout.strip() and not audit.stderr.strip(), 'post_install_package_audit_failed')
            for path, name in ((KEY, 'tailscale-archive-keyring.gpg'), (REPO, 'tailscale.list')):
                require(not path.exists() and not path.is_symlink(), 'repository_target_changed')
                with path.open('xb') as out:
                    out.write(data[name]);out.flush();os.fsync(out.fileno())
                path.chmod(0o644)
            DROP.parent.mkdir(mode=0o755, exist_ok=True)
            require(not DROP.parent.is_symlink(), 'unsafe_service_override_directory')
            with DROP.open('x') as out:
                out.write(UNIT_OVERRIDE);out.flush();os.fsync(out.fileno())
            DROP.chmod(0o644)
            require(run(['systemctl', 'daemon-reload']).returncode == 0, 'service_reload_failed')
            require(run(['systemctl', 'unmask', '--runtime', 'tailscaled.service']).returncode == 0, 'service_unmask_failed')
            masked = False
            require(run(['systemctl', 'enable', '--now', 'tailscaled.service']).returncode == 0, 'userspace_daemon_start_failed')
            state = None
            for _ in range(15):
                result = run(['tailscale', 'status', '--json'], timeout=5)
                try:
                    state = json.loads(result.stdout).get('BackendState')
                except (ValueError, AttributeError):
                    pass
                if state == 'NeedsLogin':
                    break
                time.sleep(1)
            require(state == 'NeedsLogin', 'unexpected_daemon_state')
        except Exception:
            # Failure leaves remote access disabled; do not uninstall packages or
            # disturb the existing network, SSMP, SSH or system firewall settings.
            run(['systemctl', 'disable', '--now', 'tailscaled.service'])
            if masked:
                run(['systemctl', 'unmask', '--runtime', 'tailscaled.service'])
            raise
    print('PASS: Tailscale installed in userspace mode and waiting for private owner sign-in')
    print('No enrollment, Tailscale SSH, service publishing, DNS/routes, reboot or kernel changes')


if __name__ == '__main__':
    try:
        require(len(sys.argv) == 1 or sys.argv[1:] == ['--check'], 'invalid_arguments')
        main(sys.argv[1:] == ['--check'])
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        print('FAIL: Tailscale installation needs review; category=' + reason)
        sys.exit(1)
