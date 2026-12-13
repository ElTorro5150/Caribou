"""Pinned app/Status upgrade with private scene retention and crash rollback."""
import base64
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import time
import urllib.request
import installer as files

PAYLOAD={}
PINS={}
MENU=''
STATUS=''
BASELINE=''
MENU_ID='4607bd7e-9825-5284-be7d-5e51f4815345'
STATUS_ID='51505150-5150-4515-8515-535441545553'
RELEASE=Path('/srv/frameos/releases/source-d553cc9a')
CURRENT=Path('/srv/frameos/current')
RETAIN=Path('/var/lib/steve-status-upgrade-v1')
CONTROL=Path('/var/lib/steve-status-upgrade-v1-control')
EXPECTED={'/srv/frameos/steve5150/app/steve5150/'+n for n in ('app.py','db.py','frame_status.py','frameos_control.py')}
EXPECTED.add('/usr/share/steve-terminal/init.bash')
EXPECTED.add('/usr/share/steve-remote-setup/install-steve-remote-support.py')
NEW_MODULE='/srv/frameos/steve5150/app/steve5150/frame_status.py'


def canonical(value):return files.digest(json.dumps(value,sort_keys=True,separators=(',',':')).encode())
def run(*args):return files.run(*args)


def scenes():
    if CURRENT.resolve(strict=True)!=RELEASE or RELEASE.is_symlink():raise ValueError('reviewed-runtime-required')
    p=RELEASE/'scenes.json';i=p.lstat()
    if not stat.S_ISREG(i.st_mode) or i.st_uid!=1000 or i.st_nlink!=1 or stat.S_IMODE(i.st_mode)!=0o600 or i.st_size>262144:raise ValueError('private-scene-metadata-required')
    raw=p.read_bytes();value=json.loads(raw)
    if not isinstance(value,list) or len(value)>16 or len({s['id'] for s in value})!=len(value):raise ValueError('scene-inventory-required')
    return raw,value


def write_scene(data):
    scenes();fd,name=tempfile.mkstemp(prefix='.status-',dir=RELEASE)
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchown(f.fileno(),1000,1000);os.fchmod(f.fileno(),0o600)
            f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(name,RELEASE/'scenes.json')
    finally:Path(name).unlink(missing_ok=True)


def health():
    end=time.monotonic()+45
    while time.monotonic()<end:
        try:
            with urllib.request.urlopen('http://127.0.0.1:5151/internal/frame-status',timeout=10) as r:
                value=json.load(r)
                if r.status==200 and all(k in value for k in ('network','photos','build','backups')):return
        except (OSError,ValueError):pass
        time.sleep(1)
    raise ValueError('local-status-health-required')


def recover():
    if not CONTROL.exists() or (CONTROL/'complete').exists() or (CONTROL/'recovered').exists():return
    files.safe_parent(CONTROL)
    if not (CONTROL/'operation.json').exists():return # No service/code action precedes this record.
    state=json.loads(files.read(CONTROL/'operation.json'))
    if set(state)!={'oldScene','newScene'}:raise ValueError('fixed-status-operation-required')
    if RETAIN.exists():
        tx=files.Transaction(PAYLOAD,PINS,RETAIN);tx.load()
        if not tx.rollback():raise ValueError('changed-public-files-retained-for-review')
    try:
        raw,_=scenes();old=files.read(CONTROL/'scenes.before.json')
        if files.digest(old)!=state['oldScene']:raise ValueError('retained-scenes-changed')
        if files.digest(raw)==state['newScene']:write_scene(old)
        elif files.digest(raw)!=state['oldScene']:raise ValueError('owner-scene-change-retained-for-review')
        run('/usr/bin/systemctl','start','steve5150-app.service')
        run('/usr/bin/systemctl','start','steve5150-caddy.service')
        run('/usr/bin/systemctl','restart','frameos.service')
    finally:
        run('/usr/bin/systemctl','start','steve5150-app.service')
        run('/usr/bin/systemctl','start','steve5150-caddy.service')
        run('/usr/bin/systemctl','start','steve-wifi-button.path')
    files.put(CONTROL/'recovered',b'Original public code and private scenes restored\n',0o600)


def install():
    if os.geteuid()!=0 or set(PAYLOAD)!=EXPECTED or set(PINS)!=EXPECTED-{NEW_MODULE}:raise ValueError('exact-status-payload-required')
    files.absent(CONTROL);files.safe_parent(CONTROL.parent)
    for unit in ('steve-wifi-session.service','steve-upload-wifi.service','steve-network-reset.service','steve-backup.service'):
        if files.state(unit) not in ('inactive','failed'):raise ValueError('close-network-and-backup-operations-first')
    for unit in ('frameos.service','steve5150-app.service','steve5150-caddy.service','steve-wifi-button.path'):
        if files.state(unit)!='active':raise ValueError('working-appliance-required')
    raw,old=scenes();matches=[s for s in old if s['id']==MENU_ID]
    if len(matches)!=1 or canonical(matches[0])!=BASELINE or any(s['id']==STATUS_ID for s in old):raise ValueError('public-menu-baseline-required')
    menu=json.loads(base64.b64decode(MENU,validate=True));status=json.loads(base64.b64decode(STATUS,validate=True))
    if menu.get('id')!=MENU_ID or status.get('id')!=STATUS_ID:raise ValueError('fixed-scene-identities-required')
    updated=[menu if s['id']==MENU_ID else s for s in old]+[status]
    if [s for s in updated if s['id'] not in (MENU_ID,STATUS_ID)]!=[s for s in old if s['id']!=MENU_ID]:raise ValueError('other-scenes-changed')
    data=(json.dumps(updated,separators=(',',':'),ensure_ascii=False)+'\n').encode()
    if len(data)>262144:raise ValueError('bounded-scene-file-required')
    tx=files.Transaction(PAYLOAD,PINS,RETAIN);tx.preflight()
    CONTROL.mkdir(mode=0o700)
    files.put(CONTROL/'scenes.before.json',raw,0o600,True)
    files.put(CONTROL/'operation.json',json.dumps({'oldScene':files.digest(raw),'newScene':files.digest(data)}).encode(),0o600,True)
    try:
        run('/usr/bin/systemctl','stop','steve-wifi-button.path')
        for unit in ('steve-wifi-session.service','steve-upload-wifi.service'):
            if files.state(unit) not in ('inactive','failed'):raise ValueError('network-session-started-during-admission')
        run('/usr/bin/systemctl','stop','steve5150-app.service')
        tx.install()
        if scenes()[0]!=raw:raise ValueError('scenes-changed-before-write')
        write_scene(data)
        run('/usr/bin/systemctl','start','steve5150-app.service')
        run('/usr/bin/systemctl','start','steve5150-caddy.service');health()
        run('/usr/bin/systemctl','restart','frameos.service')
        if any(files.state(u)!='active' for u in ('frameos.service','steve5150-app.service','steve5150-caddy.service')) or scenes()[0]!=data:raise ValueError('status-scene-readback-required')
        run('/usr/bin/systemctl','start','steve-wifi-button.path')
        tx.journal['complete']=True;tx.save()
        files.put(CONTROL/'complete',b'Atomic pairing and native Status installed\n',0o600,True)
        print('PASS: atomic pairing and native Status installed; original public code and private scenes retained')
    except BaseException:
        recover();raise


def main():
    if os.geteuid()!=0 or sys.argv[1:] not in (['install'],['recover']):raise ValueError('fixed-owner-action-required')
    if sys.argv[1]=='recover':recover()
    else:install()
if __name__=='__main__':main()
