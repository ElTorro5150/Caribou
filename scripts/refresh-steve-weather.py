#!/usr/bin/python3 -I
"""Bounded unprivileged weather worker; no slideshow or upload request waits."""
from __future__ import annotations
import datetime as dt
import json,os,sqlite3,stat,sys,tempfile
from pathlib import Path

sys.path.insert(0,'/srv/frameos/steve5150/app')
from steve5150.weather import DEFAULT_LATITUDE,DEFAULT_LONGITUDE,parse_settings,refresh_weather
BASE=Path('/srv/frameos/state/steve5150/app')
MAX_AGE=600

def private_read(path,cap=65536):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        i=os.fstat(f.fileno())
        if not stat.S_ISREG(i.st_mode) or i.st_uid!=os.geteuid() or i.st_nlink!=1 or stat.S_IMODE(i.st_mode)!=0o600 or i.st_size>cap:
            raise ValueError('Private weather record required')
        data=f.read(cap+1)
        if len(data)!=i.st_size:raise ValueError('Weather record changed')
        return data

def current_cache(cache,settings,now):
    try:
        value=json.loads(private_read(cache,1048576))
        expected=(settings.location['latitude'],settings.location['longitude']) if settings.location else (DEFAULT_LATITUDE,DEFAULT_LONGITUDE)
        if (value.get('latitude'),value.get('longitude'))!=expected:return False
        stamp=dt.datetime.fromisoformat(value['fetchedAt'])
        return stamp.tzinfo is not None and 0<=(now-stamp).total_seconds()<MAX_AGE and value.get('temperatureF') is not None
    except (OSError,ValueError,TypeError,KeyError,AttributeError):return False

def run(settings_path,cache_path,database,*,fetch=refresh_weather,now=None):
    settings_path,cache_path,database=map(Path,(settings_path,cache_path,database))
    try:raw=private_read(settings_path)
    except FileNotFoundError:return 'not-configured'
    settings=parse_settings(json.loads(raw))
    if not settings.enabled:return 'disabled'
    now=now or dt.datetime.now(dt.timezone.utc)
    if current_cache(cache_path,settings,now):return 'current'
    fd,name=tempfile.mkstemp(prefix='.weather-refresh-',dir=cache_path.parent)
    os.close(fd);pending=Path(name)
    try:
        # Provider waits happen before acquiring the shared application DB lock.
        fetch(pending,settings)
        private_read(pending,1048576)
        with sqlite3.connect(database.as_uri()+'?mode=rw',uri=True,timeout=1) as db:
            db.execute('BEGIN IMMEDIATE')
            if private_read(settings_path)!=raw:return 'settings-changed'
            os.replace(pending,cache_path)
            parent=os.open(cache_path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(parent)
            finally:os.close(parent)
        return 'refreshed'
    finally:pending.unlink(missing_ok=True)

def main():
    if os.geteuid()!=1000:raise ValueError('Fixed unprivileged weather worker required')
    try:result=run(BASE/'weather_settings.json',BASE/'weather_cache.json',BASE/'steve5150.sqlite3')
    except Exception as error:
        # Provider errors can contain URLs; publish only the exception class.
        print('weather-refresh=deferred category='+type(error).__name__)
        return 1
    print('weather-refresh='+result)
    return 0

if __name__=='__main__':raise SystemExit(main())
