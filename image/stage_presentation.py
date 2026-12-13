"""Non-activating SonicPad splash/display-helper assembly after overlay tests."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess

ROOT=Path('/mnt/candidate')


def main(source):
    def query(*args):return subprocess.check_output(args,text=True).strip()
    if os.geteuid()!=0 or socket.gethostname()!='steve-image-build':raise ValueError('builder-required')
    if ROOT.is_symlink() or query('findmnt','-nro','SOURCE',str(ROOT))!='/dev/vdc' or query('blockdev','--getro','/dev/vdb')!='1':raise ValueError('candidate-and-readonly-donor-required')
    # Never alter an overlay lower while its integration test is still running.
    if query('systemctl','show','steve-arm-cold-services-v3.service','-p','ActiveState','--value')!='inactive' or query('systemctl','show','steve-arm-cold-services-v3.service','-p','Result','--value')!='success':raise ValueError('finished-arm-overlay-test-required')
    if Path('/root/arm-cold-services.status').read_text().strip()!='ACTUAL_ARM_OVERLAY_PROVISIONING_APP_TLS_PASS_NOT_HARDWARE_BOOT':raise ValueError('arm-test-receipt-required')
    source=Path(source)
    result=ROOT/'etc/steve-presentation-stage.json'
    if result.exists():raise ValueError('presentation-already-staged')
    files={
        'usr/local/libexec/steve-startup-splash.py':(source/'scripts/steve-startup-splash.py').read_bytes(),
        'etc/systemd/system/steve-startup-splash.service':(source/'scripts/steve-startup-splash.service').read_bytes(),
        'usr/local/libexec/steve-display-schedule.py':(source/'admin/steve-display-schedule.py').read_bytes(),
        'usr/local/libexec/steve-display-management/display_control.py':(source/'steve5150/display_control.py').read_bytes(),
        'etc/systemd/system/steve-display-schedule.service':(source/'deploy/steve5150/steve-display-schedule.service').read_bytes().replace(b'Environment=TZ=America/Chicago',b'Environment=TZ=UTC').replace(b'InaccessiblePaths=/srv/assets /mnt/transfer',b'InaccessiblePaths=/srv/assets'),
        'etc/systemd/system/steve-display-schedule.timer':(source/'admin/steve-display-schedule.timer').read_bytes(),
        'etc/systemd/system/steve-display-control.path':(source/'deploy/steve5150/steve-display-control.path').read_bytes(),
        'etc/systemd/system/steve-display-schedule.service.d/steve-firstboot.conf':(source/'image/steve-firstboot-dependency.conf').read_bytes(),
    }
    brightness=ROOT/'bin/brightness'
    donor=Path('/mnt/public-base/usr/bin/brightness')
    if (query('findmnt','-nro','SOURCE','/mnt/public-base')!='/dev/vdb' or brightness.is_symlink() or not brightness.is_file()
            or donor.is_symlink() or not donor.is_file() or brightness.read_bytes()!=donor.read_bytes()):
        raise ValueError('unchanged-readonly-public-board-helper-required')
    files['usr/local/libexec/steve-brightness']=brightness.read_bytes()
    asset=ROOT/'srv/frameos/steve5150/app/steve5150/static/startup-splash.bgra'
    if asset.is_symlink() or asset.stat().st_size!=1024*600*4:raise ValueError('reviewed-framebuffer-asset-required')
    if asset.read_bytes()!=(source/'steve5150/static/startup-splash.bgra').read_bytes():raise ValueError('splash-source-correspondence-required')
    receipt=ROOT/'etc/steve-appliance-stage.json';saved=receipt.read_bytes();inventory=json.loads(saved)
    for relative in files:
        p=ROOT/relative
        if p.exists() or p.is_symlink():raise ValueError('existing-presentation-artifact-refused')
        for ancestor in p.parents:
            if ancestor==ROOT.parent:break
            if ancestor.is_symlink() or ancestor.exists() and (ancestor.stat().st_uid!=0 or ancestor.stat().st_mode&0o022):raise ValueError('unsafe-presentation-parent')
    default=ROOT/'srv/frameos/state/steve5150/app/display_schedule.json'
    if default.exists() or default.is_symlink():raise ValueError('unexpected-default-schedule')
    written=[]
    try:
        for relative,data in files.items():
            p=ROOT/relative;p.parent.mkdir(parents=True,exist_ok=True)
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o755 if relative.endswith('/steve-brightness') else 0o644)
            written.append(p)
            with os.fdopen(fd,'wb') as out:out.write(data);out.flush();os.fsync(out.fileno())
            if p.read_bytes()!=data:raise ValueError('presentation-readback-failed')
            inventory['artifacts'][relative]=hashlib.sha256(data).hexdigest()
        default.write_text(json.dumps({'enabled':False,'wakeTime':'07:30','sleepTime':'19:30','timezone':'UTC'})+'\n')
        written.append(default);default.chmod(0o600);os.chown(default,1000,1000)
        receipt.write_text(json.dumps(inventory,indent=2)+'\n')
        result.write_text(json.dumps({'schema':1,'splashAssetBytes':asset.stat().st_size,'splashAssetSha256':hashlib.sha256(asset.read_bytes()).hexdigest(),
                                     'displayScheduleDefaultEnabled':False,'defaultTimezone':'UTC','servicesEnabled':False,'framebufferWritten':False},indent=2)+'\n')
        subprocess.run(['sync','-f',str(ROOT)],check=True)
    except BaseException:
        receipt.write_bytes(saved);result.unlink(missing_ok=True)
        for p in reversed(written):p.unlink(missing_ok=True)
        raise
    print('SPLASH_AND_BOARD_DISPLAY_HELPERS_STAGED_DISABLED_UNTIL_FINAL_ACTIVATION_NO_FRAMEBUFFER_WRITE')


if __name__=='__main__':
    import sys
    main(sys.argv[1])
