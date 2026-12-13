"""Root broker: only pause/resume an already provisioned private support service."""
import json
import os
from pathlib import Path
import re
import socket
import stat
import struct
import subprocess
import time

SOCKET = Path('/run/steve-remote-support/control.sock')
CONFIG = Path('/etc/steve-remote-support.json')
CONFIRMATIONS = {'pause': 'Pause', 'resume': 'Resume'}


def execute(args, timeout=3):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        if os.geteuid() == 0:
            try:
                fd = os.open('/run/steve-remote-support/command.log', os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, 'w') as out:
                    os.fchmod(out.fileno(), 0o600)
                    out.write(result.stdout + '\n' + result.stderr)
            except OSError:
                pass
        raise ValueError('command_failed')
    return result.stdout


def configuration():
    for path in [CONFIG, *CONFIG.parents]:
        info = path.lstat()
        if info.st_uid != 0 or info.st_mode & 0o022 or stat.S_ISLNK(info.st_mode):
            raise ValueError('untrusted_configuration')
    fd = os.open(CONFIG, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 4096:
            raise ValueError('untrusted_configuration')
        value = json.load(stream)
    if set(value) != {'version', 'origin'} or type(value['version']) is not int or value['version'] != 1:
        raise ValueError('invalid_configuration')
    origin = value['origin']
    if not isinstance(origin, str) or not re.fullmatch(r'https://[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.ts\.net', origin) or '..' in origin:
        raise ValueError('invalid_configuration')
    return origin


def validate_serve(value, origin):
    host = origin.removeprefix('https://')
    if not isinstance(value, dict) or value.get('TCP') != {'443': {'HTTPS': True}}:
        raise ValueError('unexpected_listener_configuration')
    expected = {host + ':443': {'Handlers': {'/': {'Proxy': 'http://127.0.0.1:5152'}}}}
    funnel = value.get('AllowFunnel') or {}
    if value.get('Web') != expected or not isinstance(funnel, dict) or any(funnel.values()):
        raise ValueError('unexpected_proxy_configuration')
    if value.get('Services'):
        raise ValueError('unexpected_virtual_service')


def readiness():
    origin = configuration()
    node = json.loads(execute(['/usr/bin/tailscale', 'status', '--json']))
    own = node.get('Self') or {}
    host = origin.removeprefix('https://')
    if (node.get('BackendState') != 'Running' or 'tag:family-frame' not in (own.get('Tags') or [])
            or own.get('DNSName', '').rstrip('.') != host or host not in (node.get('CertDomains') or [])):
        raise ValueError('node_identity_not_ready')
    validate_serve(json.loads(execute(['/usr/bin/tailscale', 'serve', 'status', '--json'])), origin)
    if execute(['/usr/bin/systemctl', 'is-active', 'steve5150-remote.service']).strip() != 'active':
        raise ValueError('remote_web_not_ready')
    return origin


def snapshot():
    try:
        origin = readiness()
        prefs = json.loads(execute(['/usr/bin/tailscale', 'get', '--json']))
        paused = prefs.get('shields-up')
        if type(paused) is not bool or type(prefs.get('ssh')) is not bool:
            raise ValueError('unknown_preferences')
        return {'ok': True, 'ready': True, 'paused': paused, 'sshEnabled': prefs['ssh'], 'webUrl': origin}
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return {'ok': True, 'ready': False, 'paused': True, 'sshEnabled': False, 'webUrl': None}


def action_command(payload):
    if not isinstance(payload, dict) or set(payload) != {'action', 'confirmation'}:
        raise ValueError('invalid_action')
    action = payload.get('action')
    if not isinstance(action, str) or action not in CONFIRMATIONS or payload.get('confirmation') != CONFIRMATIONS[action]:
        raise ValueError('invalid_action')
    flags = ['--shields-up=true', '--ssh=false'] if action == 'pause' else ['--ssh=true', '--shields-up=false']
    return ['/usr/bin/tailscale', 'set', *flags]


def handle(payload):
    if payload == {'probe': True}:
        return snapshot()
    command = action_command(payload)
    # Pausing must remain available even when readiness fails. Resuming is gated
    # on exact tagged-node identity, HTTPS target, active backend and no Funnel.
    if payload['action'] == 'resume':
        readiness()
    execute(command)
    result = snapshot()
    if payload['action'] == 'resume' and (not result.get('ready') or result.get('paused') is not False or result.get('sshEnabled') is not True):
        execute(['/usr/bin/tailscale','set','--shields-up=true','--ssh=false'])
        raise ValueError('resume_postcheck_failed')
    result['ok'] = True
    return result


def main():
    import pwd
    if os.geteuid() != 0:
        raise ValueError('root_required')
    owner = pwd.getpwnam('sonic')
    if SOCKET.exists() or SOCKET.is_symlink():
        raise ValueError('existing_socket')
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(SOCKET))
    os.chown(SOCKET, 0, owner.pw_gid);os.chmod(SOCKET, 0o660)
    server.listen(4)
    last_action = 0.0
    try:
        while True:
            conn, _ = server.accept()
            with conn:
                conn.settimeout(4)
                try:
                    _, uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                    if uid not in (0, owner.pw_uid):
                        raise ValueError('peer_not_allowed')
                    data = bytearray()
                    while b'\n' not in data:
                        chunk = conn.recv(4097-len(data))
                        if not chunk or len(data)+len(chunk)>4096:
                            raise ValueError('invalid_request_size')
                        data.extend(chunk)
                    # Reject concatenated commands, not just the first line.
                    if bytes(data).count(b'\n') != 1 or not data.endswith(b'\n'):
                        raise ValueError('invalid_request_framing')
                    payload = json.loads(data)
                    if payload != {'probe': True} and time.monotonic()-last_action < 10:
                        result = {'ok': False, 'error': 'cooldown'}
                    else:
                        result = handle(payload)
                        if payload != {'probe': True}:
                            last_action = time.monotonic()
                except Exception:
                    result = {'ok': False, 'error': 'support_action_failed'}
                try:
                    conn.sendall(json.dumps(result).encode()+b'\n')
                except OSError:
                    pass
    finally:
        server.close();SOCKET.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
