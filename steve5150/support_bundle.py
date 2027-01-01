"""Portable support bundle: allowlisted settings and event summaries, never raw logs."""
import json
from pathlib import Path
import re
import shutil
import sqlite3
from contextlib import closing
from . import support

EVENTS=('upload','weather_refresh','weather_settings_updated','display_control_requested',
        'display_schedule_updated','slideshow_interval_updated','slideshow_order_updated',
        'system_control','remote_support')
RESULTS=('success','failure','requested','rejected')
CORNERS=('upper-left','upper-right','lower-left','lower-right','random')


def read_settings(path):
    try:
        with Path(path).open('r',encoding='utf-8') as source:raw=source.read(65537)
        if len(raw)>65536:return {}
        data=json.loads(raw)
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError,TypeError):return {}


def configuration(config):
    weather=read_settings(config['WEATHER_SETTINGS_FILE'])
    clean={k:weather[k] for k in ('enabled','clockEnabled','combineWidgets','showLocation','showSource') if type(weather.get(k)) is bool}
    for key,choices in (('corner',CORNERS),('clockCorner',CORNERS),('units',('fahrenheit','celsius')),('clockFormat',('12','24'))):
        if isinstance(weather.get(key),str) and weather[key] in choices:clean[key]=weather[key]
    schedule=read_settings(config['DISPLAY_SCHEDULE_FILE']);sleep={}
    if type(schedule.get('enabled')) is bool:sleep['enabled']=schedule['enabled']
    for key in ('wakeTime','sleepTime'):
        if isinstance(schedule.get(key),str) and re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',schedule[key]):sleep[key]=schedule[key]
    splash=read_settings(config['STARTUP_SPLASH_FILE'])
    return {'weatherPresentation':clean,'displaySchedule':sleep,
            'startupSplashEnabled':splash.get('enabled') if type(splash.get('enabled')) is bool else None}


def recent_events(database):
    """Query just fixed categories/results/time; never fetch secret-bearing columns."""
    try:
        uri=Path(database).resolve().as_uri()+'?mode=ro'
        with closing(sqlite3.connect(uri,uri=True,timeout=1)) as connection:
            connection.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
            connection.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
            marks=','.join('?' for _ in EVENTS)
            result_marks=','.join('?' for _ in RESULTS)
            rows=connection.execute('SELECT timestamp,event,result FROM audit WHERE event IN ('+marks+') AND result IN ('+result_marks+') ORDER BY id DESC LIMIT 100',EVENTS+RESULTS).fetchall()
        return [{'timestamp':stamp,'event':event,'result':result} for stamp,event,result in rows
                if type(stamp) is int and 946684800<=stamp<=4102444800]
    except (OSError,ValueError,sqlite3.Error):return None


def build(config,payload):
    bundle=support.bundle_snapshot(payload)
    bundle['format']='frameos-support-v2'
    bundle['configuration']=configuration(config)
    bundle['recentEvents']=recent_events(config['DATABASE'])
    try:
        disk=shutil.disk_usage(config['ASSETS_DIR'])
        bundle['storage']={'totalBytes':disk.total,'freeBytes':disk.free,'usedBytes':disk.used}
    except OSError:bundle['storage']=None
    bundle['contents']=['diagnostics','allowlisted-presentation-settings','event-category-summary']
    bundle['excluded']=['photos','filenames','credentials','keys','tokens','enrollment','network-identity','location','raw-logs','arbitrary-config-files']
    return bundle
