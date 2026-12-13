"""Bounded aggregate information for Steve's local touchscreen. Read-only."""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time
from zoneinfo import ZoneInfo
from .backup_status import backup_status
from .diagnostics import network_addresses
from .display_schedule import load_schedule
from .storage_status import storage_status
from .backup_panel import status as backup_panel_status

FRAMEOS_UNIT = os.environ.get("STEVE5150_FRAMEOS_UNIT", "frameos.service")
UNITS = (FRAMEOS_UNIT, 'steve5150-app.service', 'steve5150-caddy.service', 'steve-backup.timer')
BUILD = '/srv/frameos/current/BUILD.json'


def service_states():
    try:
        p = subprocess.run(['systemctl', 'show', *UNITS, '-p', 'Id', '-p', 'LoadState', '-p', 'ActiveState'],
            capture_output=True, text=True, check=False, timeout=2)
        result = {}
        for block in p.stdout.strip().split('\n\n'):
            row = dict(line.split('=', 1) for line in block.splitlines() if '=' in line)
            if row.get('Id') in UNITS:
                result[row['Id']] = {k: row.get(k, '') for k in ('LoadState', 'ActiveState')}
        return result
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def build_version(path=BUILD):
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(fd, 'rb') as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
                raise ValueError('invalid build record')
            record = json.loads(f.read(65537))
        def revision(value):
            return value[:7] if isinstance(value, str) and re.fullmatch('[0-9a-f]{40}', value) else None
        return {'source': revision(record.get('applianceSourceCommit')),
                'runtime': revision(record.get('components', {}).get('frameos', {}).get('sourceCommit'))}
    except (OSError, ValueError, TypeError, AttributeError):
        return {'source': None, 'runtime': None}


def photo_summary(directory):
    count = 0
    try:
        deadline = time.monotonic() + 1
        with os.scandir(directory) as entries:
            for index, entry in enumerate(entries):
                if index >= 100000 or time.monotonic() > deadline:
                    raise OSError('bounded photo inventory')
                if (not entry.name.startswith('.') and Path(entry.name).suffix.lower() in
                    {'.jpg', '.jpeg', '.png', '.heic', '.heif'} and entry.is_file(follow_symlinks=False)):
                    count += 1
        return count
    except OSError:
        return None


def snapshot(config):
    states = service_states()
    def active(unit):
        value = states.get(unit, {})
        if value.get('LoadState') != 'loaded':
            return 'unavailable'
        return 'running' if value.get('ActiveState') == 'active' else 'stopped'
    try:
        disk = shutil.disk_usage(config['ASSETS_DIR'])
        free = disk.free
    except OSError:
        free = None
    try:
        uptime = int(float(Path('/proc/uptime').read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        uptime = None
    try:
        timezone = load_schedule(config['DISPLAY_SCHEDULE_FILE']).timezone
    except (OSError, ValueError, KeyError):
        timezone = 'UTC'
    timer = states.get('steve-backup.timer', {})
    panel=backup_panel_status(config['ASSETS_DIR'],timezone)
    configured = timer.get('LoadState') == 'loaded' or panel.get('enrolled',False)
    backup = backup_status(config['BACKUP_DIR']) if configured else {}
    stamp = backup.get('lastBackupAt')
    try:
        last = datetime.fromtimestamp(stamp, ZoneInfo(timezone)).strftime('%b %d, %I:%M %p') if stamp else 'None yet'
    except (ValueError, TypeError, OverflowError, KeyError):
        last = 'Unavailable'
    label = 'Not configured' if not configured else (backup.get('issue') or ('Running' if backup.get('running') else 'Ready'))
    return {'network': network_addresses(), 'drives': storage_status(), 'backupPanel': panel, 'slideshow': active(FRAMEOS_UNIT),
            'uploader': 'running' if all(active(u) == 'running' for u in UNITS[1:3]) else 'unavailable',
            'photos': photo_summary(config['ASSETS_DIR']), 'freeBytes': free, 'uptimeSeconds': uptime,
            'backups': {'configured': configured, 'label': label, 'last': last, 'timezone': timezone},
            'build': build_version(), 'observedAt': int(time.time())}
