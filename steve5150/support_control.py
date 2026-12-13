"""Unprivileged client for the fixed-action private remote-support broker."""
import hashlib
import json
from pathlib import Path
import socket
from .system_control import trusted_file

BROKER = Path('/usr/local/libexec/steve-remote-support-broker.py')
SOCKET = Path('/run/steve-remote-support/control.sock')
BROKER_SHA256 = '4c6720ea2e305e53e25b7811b7d64e9bd72c176f0542e6f9954ff20feaf9e6ad'
CONFIRMATIONS = {'pause': 'Pause', 'resume': 'Resume'}


def trusted_broker():
    try:
        info = SOCKET.lstat()
        return (trusted_file(BROKER) and hashlib.sha256(BROKER.read_bytes()).hexdigest() == BROKER_SHA256
                and SOCKET.is_socket() and info.st_uid == 0 and not info.st_mode & 0o007)
    except OSError:
        return False


def exchange(payload):
    if not trusted_broker():
        raise ValueError('support_control_not_installed')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(26)
        connection.connect(str(SOCKET))
        connection.sendall(json.dumps(payload).encode()+b'\n')
        data = bytearray()
        while b'\n' not in data:
            chunk = connection.recv(4097-len(data))
            if not chunk or len(data)+len(chunk)>4096:
                raise ValueError('invalid_response')
            data.extend(chunk)
    return json.loads(data)


def status():
    fallback = {'installed': False, 'ready': False, 'paused': True, 'sshEnabled': False, 'webUrl': None}
    try:
        result = exchange({'probe': True})
        if result.get('ok') is not True or any(type(result.get(k)) is not bool for k in ('ready','paused','sshEnabled')):
            return fallback
        return {**fallback, **{k:result[k] for k in ('ready','paused','sshEnabled','webUrl')}, 'installed': True}
    except (OSError, ValueError, AttributeError, TypeError):
        return fallback


def request_action(action):
    if not isinstance(action, str) or action not in CONFIRMATIONS:
        raise ValueError('invalid_action')
    try:
        result = exchange({'action':action,'confirmation':CONFIRMATIONS[action]})
        if result.get('ok') is True:
            return {'ok':True}
        return {'ok':False,'error':'cooldown' if result.get('error')=='cooldown' else 'support_action_failed'}
    except (OSError, ValueError, TypeError, AttributeError):
        return {'ok':False,'error':'support_action_failed'}
