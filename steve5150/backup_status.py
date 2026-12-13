"""Bounded, read-only backup summaries. Never read or expose archive contents."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import subprocess
import time
from .backup_panel import status as backup_panel_status

PATTERN=re.compile(r"steve-([0-9]{8}T[0-9]{6}-[0-9]{6})Z[.]tar")

def unit_properties(unit, fields):
    try:
        result=subprocess.run(["systemctl","show",unit,*["--property="+field for field in fields]],capture_output=True,text=True,check=True,timeout=2,env={**os.environ,"LC_ALL":"C","TZ":"UTC"})
        return dict(line.split("=",1) for line in result.stdout.splitlines() if "=" in line)
    except (OSError,subprocess.SubprocessError,ValueError):return None

def system_time(value):
    try:return datetime.strptime(value,"%a %Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError,ValueError):return None

def backup_status(directory, now=None):
    now=time.time() if now is None else now
    panel=backup_panel_status(now=now)
    if panel.get('available') and panel.get('enrolled'):
        timer=unit_properties('steve-touch-backup.timer',['ActiveState','NextElapseUSecRealtime','LastTriggerUSec'])
        last=panel.get('last')
        try:last_at=datetime.fromisoformat(last['createdAt']).timestamp() if last else None
        except (ValueError,KeyError,TypeError):last_at=None
        active=bool(timer and timer.get('ActiveState')=='active')
        working=panel['state']=='working'
        issue=None if working else ('Backup drive needs attention' if panel['state'] in ('error','unavailable') else
              'Nightly backups are off' if not active else 'No verified backup yet' if last_at is None else
              'Last backup is more than 36 hours old' if now-last_at>36*3600 else None)
        return {'available':True,'timerActive':active,'running':working,'lastBackupAt':last_at,
                'nextRunAt':system_time(timer.get('NextElapseUSecRealtime')) if timer else None,
                'lastScheduledAt':system_time(timer.get('LastTriggerUSec')) if timer else None,
                'lastResult':None,'count':None,'bytes':0,'retainedLimit':None,'issue':issue}
    timer=unit_properties("steve-backup.timer",["ActiveState","NextElapseUSecRealtime","LastTriggerUSec"])
    service=unit_properties("steve-backup.service",["ActiveState","Result"])
    emmc_id = os.environ.get("CARIBOU_EMMC_BACKUP_DEVICE_ID")
    archives=[];readable=True
    try:
        root=Path(directory)
        if root.is_symlink():raise OSError("unsafe directory")
        if emmc_id is not None:
            dev = root.stat().st_dev
            if (root.resolve() != root or dev == root.parent.stat().st_dev
                    or emmc_id != f"{os.major(dev)}:{os.minor(dev)}"):
                raise OSError("dedicated backup mount unavailable")
        for index,path in enumerate(root.iterdir()):
            if index>=128:raise OSError("unexpected backup inventory")
            match=PATTERN.fullmatch(path.name)
            if not match or path.is_symlink() or not path.is_file():continue
            stat=path.stat()
            if os.name=="posix" and (stat.st_uid!=os.getuid() or stat.st_mode & 0o077):continue
            try:stamp=datetime.strptime(match[1],"%Y%m%dT%H%M%S-%f").replace(tzinfo=timezone.utc).timestamp()
            except ValueError:continue
            if stat.st_size>0 and stamp<=now+300:archives.append((stamp,stat.st_size))
    except OSError:readable=False
    last=max((stamp for stamp,size in archives),default=None)
    active=timer is not None and timer.get("ActiveState")=="active"
    running=service is not None and service.get("ActiveState")=="activating"
    result=service.get("Result") if service else None
    next_run=system_time(timer.get("NextElapseUSecRealtime")) if timer else None
    scheduled=system_time(timer.get("LastTriggerUSec")) if timer else None
    issue=None
    if not timer or not service or not readable:issue="Backup status unavailable"
    elif not active:issue="Nightly backups are off"
    elif running:pass
    elif result not in ("success",None,""):issue="Last backup attempt failed"
    elif last is None:issue="No backup bundle found"
    elif now-last>36*3600:issue="Last backup is more than 36 hours old"
    elif next_run is None:issue="Next backup time unavailable"
    return {"available":bool(timer and service and readable),"timerActive":active,"running":running,"lastBackupAt":last,"nextRunAt":next_run,"lastScheduledAt":scheduled,"lastResult":result,"count":len(archives),"bytes":sum(size for stamp,size in archives),"retainedLimit":2 if emmc_id is not None else 7,"issue":issue}
