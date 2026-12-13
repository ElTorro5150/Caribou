"""Restore admission only. Never replace code, network state or live identity.

Healthy-frame restore retains its current CA/SSH keys and safely merges enrolled
devices. Fresh-image identity recovery continues to use the explicit, separately
reviewed first-boot path. Neither path imports active sessions or pairing links.
"""
import base64
from dataclasses import asdict
import json
import tarfile
from bundle import read_manifest, unique, verify
from identity_recovery import credential, MAX_CREDENTIALS, parse_bundle
from steve5150.display_schedule import schedule_from_json
from steve5150.weather import parse_settings


def merge_credentials(current, saved):
    def rows(values):
        if not isinstance(values, list) or len(values) > MAX_CREDENTIALS:
            raise ValueError('credential limit exceeded')
        result = {}
        for value in values:
            item = credential(value)
            if item['credential_id'] in result: raise ValueError('duplicate credential')
            result[item['credential_id']] = item
        return result
    result = rows(saved)
    for ident, live in rows(current).items():
        old = result.get(ident)
        if old:
            if old['public_key'] != live['public_key']:
                raise ValueError('credential key changed')
            live['sign_count'] = max(live['sign_count'], old['sign_count'])
            live['revoked_at'] = max((v for v in (old['revoked_at'], live['revoked_at']) if v is not None), default=None)
            live['last_used_at'] = max((v for v in (old['last_used_at'], live['last_used_at']) if v is not None), default=None)
        result[ident] = live
    if len(result) > MAX_CREDENTIALS: raise ValueError('merged credential limit exceeded')
    return [result[ident] for ident in sorted(result)]


def settings(name, raw):
    value = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(value, dict): raise ValueError('settings object required')
    if name == 'display_schedule.json':
        if set(value) - {'enabled', 'timezone', 'wakeTime', 'sleepTime'}:
            raise ValueError('unexpected display settings')
        schedule = schedule_from_json(value)
        return {'enabled': schedule.enabled, 'timezone': schedule.timezone,
                'wakeTime': schedule.wake_time, 'sleepTime': schedule.sleep_time}
    if name == 'weather_settings.json':
        return asdict(parse_settings(value))
    if name == 'startup_splash.json':
        from steve5150.startup_splash import artwork_catalog, validate
        return validate(value, artwork_catalog() if set(value) != {'enabled'} else None)
    if name == 'slideshow.json' and {'interval'} <= set(value) <= {'interval','imageOrder'} and type(value['interval']) is int and value['interval'] in {15,30,60,300,900,1200,1800,3600}:
        if 'imageOrder' not in value or value['imageOrder'] in ('random','alphabetical'):
            return value
    raise ValueError('unsupported settings')


def admit(path, expected_digest, current_identity, current_credentials, hostname):
    """Validate all content before a live controller can construct its transaction."""
    summary = verify(path, expected_digest)
    with tarfile.open(path, 'r:') as archive:
        manifest = read_manifest(archive)
        raw = archive.extractfile('identity.json').read()
        selection = json.loads(archive.extractfile('identity-selection.json').read(), object_pairs_hook=unique)
        for field in ('caSha256', 'sshPublicKey'):
            if selection.get(field) != current_identity.get(field):
                raise ValueError('backup belongs to a different frame identity')
        _, saved = parse_bundle(raw, selection, hostname)
        # parse_bundle returns decoded credential keys; merge's admission always
        # normalizes both sides through the same public schema validator.
        saved = [{**row, 'public_key': base64.b64encode(row['public_key']).decode()} for row in saved]
        restored_settings = {}
        for name in manifest['files']:
            if name.startswith('settings/'):
                leaf = name.split('/')[1]
                restored_settings[leaf] = settings(leaf, archive.extractfile(name).read())
        return {'summary': summary, 'credentials': merge_credentials(current_credentials, saved),
                'settings': restored_settings,
                'photos': {name: value for name, value in manifest['files'].items() if name.startswith('photos/')}}
