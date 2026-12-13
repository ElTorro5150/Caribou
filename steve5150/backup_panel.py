"""Read the root worker's public summary. Never request a backup or read archives."""
from datetime import datetime
import json
import os
from pathlib import Path
import stat
import time
import secrets
from zoneinfo import ZoneInfo


def request_status(assets):
    """Refresh public drive metadata only; this channel cannot back up/restore."""
    if not hasattr(os,'geteuid') or os.geteuid()!=1000:return
    parent=Path(assets)/'.steve-control'
    temporary=parent/('.backup-status-'+secrets.token_hex(8))
    try:
        info=parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=1000 or stat.S_IMODE(info.st_mode)!=0o700:return
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as out:os.fchmod(out.fileno(),0o600);out.write(b'status\n');out.flush();os.fsync(out.fileno())
        os.replace(temporary,parent/'backup-status-request')
    except OSError:pass
    finally:
        try:temporary.unlink(missing_ok=True)
        except OSError:pass


def status(assets='/srv/assets', timezone='UTC', *, owner=0, now=None):
    fallback={'available':False,'state':'unavailable','message':'Refresh to check backup drive setup.',
              'enrolled':False,'last':None,'preview':None}
    try:
        fd=os.open(Path(assets)/'.steve-control/backup-status.json',os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=owner or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o644 or info.st_size>4096:
                raise ValueError('public summary metadata')
            value=json.loads(stream.read(4097))
        if not isinstance(value,dict) or set(value)!={'schema','state','message','observedAt','last','preview','enrolled'} or type(value['schema']) is not int or value['schema']!=1 or type(value['enrolled']) is not bool:
            raise ValueError('fixed public summary schema')
        if value['state'] not in {'ready','unavailable','error','preview','checking','working'}:
            raise ValueError('fixed public state')
        if not isinstance(value['message'],str) or len(value['message'])>240 or any(ord(c)<32 for c in value['message']):
            raise ValueError('bounded public message')
        now=time.time() if now is None else now
        if type(value['observedAt']) is not int or not -300 <= now-value['observedAt']:
            raise ValueError('stale public summary')
        if now-value['observedAt']>60:request_status(assets)
        for field in ('last','preview'):
            record=value[field]
            if record is None:continue
            if not isinstance(record,dict) or set(record)!={'createdAt','photoCount'} or type(record['photoCount']) is not int or not 0<=record['photoCount']<=50000:
                raise ValueError('bounded backup summary')
            stamp=datetime.fromisoformat(record['createdAt'])
            if stamp.utcoffset() is None:raise ValueError('timestamp timezone required')
            record['label']=stamp.astimezone(ZoneInfo(timezone)).strftime('%b %d, %Y %I:%M %p')
        if value['state']=='preview' and now-value['observedAt']>120:
            value['state']='ready';value['preview']=None;value['message']='Restore preview expired. Tap Restore Backup to check it again.'
        elif now-value['observedAt']>180:
            value['state']='unavailable';value['message']='Refreshing backup drive status.'
        return {**value,'available':True}
    except (OSError,ValueError,TypeError,KeyError,OverflowError):
        request_status(assets)
        return fallback
