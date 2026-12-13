"""Trusted configuration for a separate loopback-only remote SSMP instance.

Remote access retains passkey authentication. Tailscale identity headers never
authenticate a user here, so spoofing them on the LAN cannot bypass enrollment.
"""
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit

CONFIG = Path('/etc/steve-remote-support.json')


def parse_configuration(value):
    if not isinstance(value, dict) or set(value) != {'version', 'origin'} or type(value['version']) is not int or value['version'] != 1:
        raise ValueError('invalid_remote_configuration')
    origin = value['origin']
    if not isinstance(origin, str) or len(origin) > 260:
        raise ValueError('invalid_remote_origin')
    url = urlsplit(origin)
    host = url.hostname or ''
    if (url.scheme != 'https' or not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.ts\.net', host)
            or '..' in host or origin != 'https://' + host or url.path or url.query or url.fragment):
        raise ValueError('invalid_remote_origin')
    return {'ORIGIN': origin, 'RP_ID': host}


def load_configuration(path=CONFIG):
    path = Path(path)
    for parent in path.parents:
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError('untrusted_remote_configuration_parent')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'r') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_nlink != 1 or info.st_size > 4096:
            raise ValueError('untrusted_remote_configuration')
        return parse_configuration(json.load(source))
