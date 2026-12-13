"""Pinned direct-upload menu upgrade, retained private scene rollback."""
import base64,hashlib,json,os,stat,subprocess,sys,tempfile,time
from pathlib import Path
import installer as files
PAYLOAD={}
PINS={}
MENU=''
MENU_ID='4607bd7e-9825-5284-be7d-5e51f4815345'
BASELINE='7b72dd9756d9526bde5d5be9cdc7122d7b17f488bbe362b1c182d148b2069c07'
RELEASE=Path('/srv/frameos/releases/source-d553cc9a')
CURRENT=Path('/srv/frameos/current')
RETAIN=Path('/var/lib/steve-upload-menu-install-v1')
UNIT='/etc/systemd/system/steve-wifi-button.service'
TARGETS={UNIT,'/usr/local/libexec/steve-wifi-pilot/wifi_request.py',
 '/usr/local/libexec/steve-wifi-pilot/consume_wifi_request.py',
 '/usr/local/libexec/steve-network-portal/session_supervisor.py',
 '/usr/local/libexec/steve-network-portal/chooser.py','/usr/local/libexec/steve-upload-wifi/ui.py'}

def canonical(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def run(*args):return files.run(*args)
def scene_data():
    if CURRENT.resolve(strict=True)!=RELEASE or RELEASE.is_symlink():raise ValueError('reviewed-runtime-release-required')
    path=RELEASE/'scenes.json';i=path.lstat()
    if not stat.S_ISREG(i.st_mode) or i.st_uid!=1000 or i.st_nlink!=1 or stat.S_IMODE(i.st_mode)!=0o600:raise ValueError('private-scene-file-required')
    data=path.read_bytes();value=json.loads(data)
    if not isinstance(value,list) or sum(s.get('id')==MENU_ID for s in value)!=1:raise ValueError('fixed-menu-inventory-required')
    return data,value
def write_scene(data):
    scene_data();path=RELEASE/'scenes.json'
    fd,name=tempfile.mkstemp(prefix='.menu-upgrade-',dir=RELEASE)
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchown(f.fileno(),1000,1000);os.fchmod(f.fileno(),0o600);f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(name,path)
    finally:Path(name).unlink(missing_ok=True)
def recover():
    if not RETAIN.exists() or (RETAIN/'recovered').exists():return
    transaction=files.Transaction(PAYLOAD,PINS,RETAIN);transaction.load()
    if transaction.journal['complete']:return
    state=RETAIN/'scene-state.json'
    if state.exists():
        value=json.loads(files.read(state));old=files.read(RETAIN/'scenes.before.json')
        current,_=scene_data();digest=files.digest(current)
        if files.digest(old)!=value['old']:raise ValueError('retained-scenes-changed')
        if digest==value['new']:write_scene(old)
        elif digest!=value['old']:raise ValueError('changed-scenes-retained-for-review')
    if not transaction.rollback():raise ValueError('changed-code-retained-for-review')
    run('/usr/bin/systemctl','daemon-reload')
    if state.exists():run('/usr/bin/systemctl','restart','frameos.service')
    run('/usr/bin/systemctl','start','steve-wifi-button.path')
    files.put(RETAIN/'recovered',b'Original code and private scenes restored\n',0o600)
def install():
    if os.geteuid()!=0 or set(PAYLOAD)!=TARGETS or set(PINS)!=TARGETS:raise ValueError('exact-reviewed-menu-upgrade-required')
    if files.state('steve-wifi-session.service') not in ('inactive','failed') or files.state('steve-upload-wifi.service') not in ('inactive','failed'):raise ValueError('close-upload-and-wifi-before-upgrade')
    if files.state('frameos.service')!='active' or files.state('steve-wifi-button.path')!='active':raise ValueError('working-frame-and-watcher-required')
    original,scenes=scene_data();old=next(s for s in scenes if s['id']==MENU_ID)
    if canonical(old)!=BASELINE:raise ValueError('public-menu-baseline-changed')
    menu=json.loads(base64.b64decode(MENU,validate=True))
    if menu.get('id')!=MENU_ID:raise ValueError('fixed-menu-required')
    updated=[menu if s['id']==MENU_ID else s for s in scenes]
    if [s for s in updated if s['id']!=MENU_ID]!=[s for s in scenes if s['id']!=MENU_ID]:raise ValueError('unrelated-scenes-changed')
    data=(json.dumps(updated,separators=(',',':'),ensure_ascii=False)+'\n').encode()
    transaction=files.Transaction(PAYLOAD,PINS,RETAIN);transaction.preflight()
    run('/usr/bin/systemctl','stop','steve-wifi-button.path')
    try:
        transaction.install()
        files.put(RETAIN/'scenes.before.json',original,0o600,True)
        files.put(RETAIN/'scene-state.json',(json.dumps({'old':files.digest(original),'new':files.digest(data)})+'\n').encode(),0o600,True)
        if scene_data()[0]!=original:raise ValueError('scene-changed-before-install')
        write_scene(data)
        run('/usr/bin/systemd-analyze','--man=no','verify',UNIT)
        run('/usr/bin/systemctl','daemon-reload')
        run('/usr/bin/systemctl','restart','frameos.service')
        time.sleep(2)
        for unit in ('frameos.service','steve5150-app.service','steve5150-caddy.service'):
            if files.state(unit)!='active':raise ValueError('working-frame-health-required')
        if scene_data()[0]!=data:raise ValueError('scene-readback-mismatch')
        run('/usr/bin/systemctl','start','steve-wifi-button.path')
        transaction.journal['complete']=True;transaction.save()
        print('PASS: fifth main-menu upload button installed; Status retained; upload starts only after its explicit tap')
        print('Other scenes and owner data retained; no reboot, active network switch or AP activation performed')
    except BaseException:
        if RETAIN.exists():recover()
        else:run('/usr/bin/systemctl','start','steve-wifi-button.path')
        raise
def main():
    if len(sys.argv)!=2 or sys.argv[1] not in ('install','recover') or os.geteuid()!=0:raise ValueError('fixed-maintenance-action-required')
    if sys.argv[1]=='recover':recover()
    else:install()
if __name__=='__main__':main()
