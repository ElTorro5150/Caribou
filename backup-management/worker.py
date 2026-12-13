"""Root entry: fixed actions, hash-checked code, private durable state, no shell."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

HERE = Path(__file__).resolve().parent
MODULES = {'worker.py','bundle.py','controller.py','restore_policy.py','restore_transaction.py',
           'storage.py','linux_adapter.py','button_request.py','commission.py','enrollment.py'}
DEPENDENCIES = {'/usr/lib/steve-firstboot/'+name for name in
                ('firstboot_files.py','identity_export.py','identity_recovery.py','bootstrap_config.py')}
APP = Path('/srv/frameos/steve5150/app/steve5150')
DEPENDENCIES.update(str(APP/name) for name in ('__init__.py','db.py','weather.py','display_schedule.py','frameos_control.py'))
DEPENDENCIES.update('/usr/local/libexec/steve-network-recovery/'+name for name in ('backup_export.py','settings_store.py','reset_control.py'))


def trusted_read(path,limit=262144):
    for parent in (path.parent,*path.parent.parents):
        info=parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
            raise ValueError('trusted code parents required')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022 or info.st_nlink!=1 or info.st_size>limit:
            raise ValueError('trusted code required')
        data=stream.read(limit+1)
        if len(data)!=info.st_size:raise ValueError('code changed')
        return data


def verify_code():
    record=json.loads(trusted_read(HERE/'inventory.json',65536))
    if set(record)!={'schema','files','dependencies'} or type(record['schema']) is not int or record['schema']!=1 or set(record['files'])!=MODULES:
        raise ValueError('fixed code inventory required')
    for name,expected in record['files'].items():
        if hashlib.sha256(trusted_read(HERE/name)).hexdigest()!=expected:raise ValueError('code inventory mismatch')
    dependencies=record['dependencies']
    if not isinstance(dependencies,dict) or set(dependencies)!=DEPENDENCIES:
        raise ValueError('trusted dependency inventory required')
    for name,expected in dependencies.items():
        p=Path(name)
        if name not in DEPENDENCIES and not (p.parent==APP and p.suffix=='.py'):
            raise ValueError('fixed dependency paths required')
        if hashlib.sha256(trusted_read(p)).hexdigest()!=expected:raise ValueError('dependency inventory mismatch')


def main():
    if os.geteuid()!=0 or sys.argv[1:] not in (['run'],['recover'],['boot-recover'],['post'],['nightly'],['status']):
        raise ValueError('fixed privileged invocation required')
    verify_code()
    sys.path[:0]=[str(HERE),'/usr/lib/steve-firstboot',str(APP.parent)]
    import fcntl
    from linux_adapter import LinuxAdapter
    from controller import Controller
    import button_request
    import storage
    adapter=LinuxAdapter()
    lock=os.open(adapter.state/'operation.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return  # Another bounded worker owns recovery too.
        mode=sys.argv[1]
        controller=Controller(adapter)
        if mode=='status':
            adapter.consume_status_request();adapter.status();return
        if mode=='post':adapter.apply_pending_slideshow();return
        if mode=='boot-recover':
            adapter.ensure_control();controller.recover(resume=False);adapter.status();return
        if mode=='recover':controller.recover();return
        if mode=='nightly':action='backup'
        else:
            value=json.loads(storage.private_read(button_request.ENTRY,owner=1000,cap=1024))
            action=button_request.validate(value,adapter.boot_id(),adapter.monotonic())
            if adapter.record('last-request')==value['nonce']:raise ValueError('request already consumed')
            adapter.save('last-request',value['nonce'])
        try:controller.perform(action)
        except BaseException:
            # Only a fixed public message leaves the root worker. Journals retain
            # recovery state privately; no paths, filenames, tokens or keys leak.
            adapter.publish('error','Operation could not finish. Leave the backup drive connected and refresh status.')
            raise
    finally:os.close(lock)


if __name__=='__main__':
    try:main()
    except Exception as error:
        print('Backup operation stopped: '+type(error).__name__,file=sys.stderr)
        raise SystemExit(1) from None
