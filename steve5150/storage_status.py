"""Read-only filesystem usage without opening disks or mounting unknown media.

Used + free = filesystem capacity. Free includes reserved blocks; available is
reported separately because an ordinary uploader cannot use reserved space.
Device capacity is not substituted for filesystem usage on an unmounted drive.
"""
import os
from pathlib import Path
import re


def _read(path, limit=1048576):
    with path.open('r', encoding='utf-8') as stream:
        value = stream.read(limit + 1)
    if len(value) > limit:
        raise ValueError('storage inventory limit')
    return value


def _unescape(value):
    return re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), value)


def mounts(text):
    result = {}
    for line in text.splitlines()[:4096]:
        fields = line.split()
        if len(fields) < 10 or '-' not in fields or not re.fullmatch(r'\d+:\d+', fields[2]):
            continue
        # Prefer the real filesystem root to a bind mount of a subdirectory.
        if fields[3] != '/':
            continue
        path = _unescape(fields[4])
        if path == '/':
            result[fields[2]] = path
        else:
            result.setdefault(fields[2], path)
    return result


def usage(path, device, *, stat=os.stat, statvfs=None):
    """Check the mount's device before AND after measuring; removal is unavailable."""
    statvfs = statvfs or getattr(os, 'statvfs', None)
    if statvfs is None:
        raise OSError('filesystem measurement unavailable')
    expected = tuple(map(int, device.split(':')))
    before = stat(path).st_dev
    if (os.major(before), os.minor(before)) != expected:
        raise OSError('mount no longer present')
    value = statvfs(path)
    if stat(path).st_dev != before:
        raise OSError('mount changed')
    total = value.f_blocks * value.f_frsize
    free = value.f_bfree * value.f_frsize
    available = value.f_bavail * value.f_frsize
    if not 0 <= available <= free <= total or total <= 0:
        raise ValueError('invalid filesystem usage')
    return {'totalBytes': total, 'usedBytes': total - free, 'freeBytes': free,
            'availableBytes': available}


def storage_status(sys_block=Path('/sys/block'), mountinfo=Path('/proc/self/mountinfo'), measure=usage):
    rows = []
    try:
        mounted = mounts(_read(mountinfo))
        root_device = next((dev for dev, path in mounted.items() if path == '/'), None)
        external_index = 0
        onboard_found = False
        for disk in sorted(sys_block.iterdir())[:64]:
            if not re.fullmatch(r'(sd[a-z]+|mmcblk\d+|nvme\d+n\d+)', disk.name):
                continue
            external = any(re.fullmatch(r'usb\d+', part) for part in disk.resolve().parts)
            if external:
                external_index += 1
                label = f'External drive {external_index}'
            elif disk.name.startswith('nvme'):
                label = f'NVMe ({disk.name})'
            elif disk.name.startswith('mmcblk'):
                try:
                    card_type = _read(disk / 'device' / 'type', 32).strip()
                except (OSError, ValueError):
                    card_type = ''
                label = {'SD': 'SD card', 'MMC': 'eMMC'}.get(card_type, 'MMC storage')
            else:
                continue
            try:
                drive_bytes = int(_read(disk / 'size', 32).strip()) * 512
            except (OSError, ValueError):
                drive_bytes = None
            try:
                partitions = [part for part in sorted(disk.iterdir()) if (part / 'partition').is_file()][:32]
            except OSError:
                continue
            for index, volume in enumerate(partitions or [disk], 1):
                try:
                    device = _read(volume / 'dev', 32).strip()
                    capacity = int(_read(volume / 'size', 32).strip()) * 512
                    suffix = _read(volume / 'partition', 32).strip() if partitions and not external else index
                except (OSError, ValueError):
                    continue
                if not re.fullmatch(r'\d+:\d+', device) or capacity <= 0:
                    continue
                is_system = device == root_device and not external
                onboard_found |= is_system
                volume_label = label
                if external and len(partitions) > 1:
                    volume_label += f' / volume {index}'
                elif not external and partitions:
                    volume_label += f' / partition {suffix}'
                if is_system:
                    volume_label += ' (system)'
                row = {'id': f'external-{external_index}-{index}' if external else volume.name,
                       'label': volume_label, 'kind': 'external' if external else 'internal',
                       'driveId': disk.name, 'driveLabel': label, 'driveBytes': drive_bytes,
                       'partition': str(suffix) if partitions else None,
                       'state': 'unmounted', 'system': is_system, 'deviceBytes': capacity}
                if device in mounted:
                    try:
                        row.update(measure(mounted[device], device))
                        row['state'] = 'mounted'
                    except (OSError, ValueError):
                        row['state'] = 'unavailable'
                rows.append(row)
        if root_device and not onboard_found:
            row = {'id': 'onboard', 'label': 'Onboard storage', 'kind': 'onboard', 'state': 'mounted'}
            try:
                row.update(measure('/', root_device))
            except (OSError, ValueError):
                row['state'] = 'unavailable'
            rows.insert(0, row)
        if not external_index:
            rows.append({'id': 'external', 'label': 'External drive', 'kind': 'external', 'state': 'disconnected'})
        return {'available': True, 'drives': rows}
    except (OSError, ValueError):
        return {'available': False, 'drives': rows}
