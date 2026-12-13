"""Exact public backup addon payload; enrollment/archives are never inputs."""
import hashlib
import json
from pathlib import Path

LIB='usr/local/libexec/steve-backup-panel/'
PYTHON=('worker.py','bundle.py','controller.py','restore_policy.py','restore_transaction.py',
        'storage.py','linux_adapter.py','button_request.py','commission.py','enrollment.py')
UNITS=('steve-backup-button.path','steve-backup-button.service','steve-touch-backup.service',
       'steve-backup-status.path','steve-backup-status.service','steve-backup-recover.service',
       'steve-backup-post.service','steve-touch-backup-nightly.service','steve-touch-backup.timer')
GUARDS=('frameos.service','steve5150-caddy.service','steve-wifi-button.path','steve-touch-wake.path',
        'steve-touch-wake.service','steve-display-control.path','steve-display-schedule.timer','steve-display-schedule.service',
        'steve5150-remote.service','steve5150-tailnet.service')


def source_map():
    result={LIB+name:'backup-management/'+name for name in PYTHON}
    result.update({'etc/systemd/system/'+name:'backup-management/'+name for name in UNITS})
    result.update({'etc/systemd/system/'+name+'.d/steve-backup-recovery.conf':'backup-management/recovery-guard.conf' for name in GUARDS})
    result['etc/systemd/system/steve5150-app.service.d/steve-backup-recovery.conf']='backup-management/uploader-recovery-guard.conf'
    return result


def dependencies():
    result={'usr/lib/steve-firstboot/'+name:'image/'+name for name in
            ('firstboot_files.py','identity_recovery.py','identity_export.py','bootstrap_config.py')}
    result.update({'srv/frameos/steve5150/app/steve5150/'+name:'steve5150/'+name for name in
                   ('__init__.py','db.py','weather.py','display_schedule.py','frameos_control.py')})
    result.update({'usr/local/libexec/steve-network-recovery/'+name:'network-recovery/'+name for name in
                   ('backup_export.py','settings_store.py','reset_control.py')})
    return result


def payload(source):
    source=Path(source)
    files={target:(source/name).read_bytes() for target,name in source_map().items()}
    metadata={'schema':1,'files':{name:hashlib.sha256(files[LIB+name]).hexdigest() for name in PYTHON},
              'dependencies':{'/'+target:hashlib.sha256((source/name).read_bytes()).hexdigest() for target,name in dependencies().items()}}
    files[LIB+'inventory.json']=(json.dumps(metadata,sort_keys=True)+'\n').encode()
    return files
