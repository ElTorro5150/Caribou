"""Fixed Linux adapter. All owner data stays on the frame/enrolled drive."""
import base64
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import tarfile
import time

import bundle
from controller import UNITS, BACKUP_WRITERS
from identity_export import snapshot as identity_snapshot
from identity_recovery import CA_BASE, SSH_PUBLIC, public_key, database_bytes
from restore_policy import admit, settings
from restore_transaction import Transaction
import storage

ARCHIVE = re.compile(r'backup-\d{8}T\d{6}Z-[0-9a-f]{8}[.]tar')
CHECKPOINT = re.compile('[0-9a-f]{32}')


def directory(path):
    for parent in reversed(path.parents):
        info=parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError('trusted directory parents required')
    try:path.mkdir(mode=0o700)
    except FileExistsError:pass
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError('private root directory required')
    return path


def atomic(path, data, mode=0o600):
    temporary=path.with_name('.backup-'+secrets.token_hex(12))
    try:
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
        with os.fdopen(fd,'wb') as out:
            os.fchmod(out.fileno(),mode);out.write(data);out.flush();os.fsync(out.fileno())
        os.replace(temporary,path)
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:temporary.unlink(missing_ok=True)


def data_file(path, owner=1000, cap=65536, optional=False, public=False):
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:
        if optional:return None
        raise
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != owner or info.st_nlink != 1 or info.st_mode & (0o022 if public else 0o027) or info.st_size > cap:
            raise ValueError('private data file required')
        data=stream.read(cap+1)
        after=os.fstat(stream.fileno())
        if len(data)!=info.st_size or (info.st_mtime_ns,info.st_ctime_ns)!=(after.st_mtime_ns,after.st_ctime_ns):
            raise ValueError('source changed during capture')
        return data


class LinuxAdapter:
    def __init__(self, root=Path('/')):
        self.root=Path(root)
        self.state=directory(self.root/'var/lib/steve-backup-panel')
        self.assets=self.root/'srv/assets'
        self.app=self.root/'srv/frameos/state/steve5150/app'
        self.frame=self.root/'srv/frameos/state/frameos/frame.json'
        self.volume=None

    def control_directory(self, create=False):
        assets = os.open(self.assets, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(assets)
            if info.st_uid != 1000 or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError('private photo root metadata required')
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            try: control = os.open('.steve-control', flags, dir_fd=assets)
            except FileNotFoundError:
                if not create: raise
                os.mkdir('.steve-control', mode=0o700, dir_fd=assets)
                control = os.open('.steve-control', flags, dir_fd=assets)
            try:
                info = os.fstat(control)
                if create and info.st_uid == 0 and stat.S_IMODE(info.st_mode) == 0o700 and not os.listdir(control):
                    # Retry after power failed between mkdir and chown. Never
                    # adopt a populated root directory or change the photo root.
                    os.fchown(control, 1000, 1000)
                    os.fsync(control); os.fsync(assets)
                info = os.fstat(control)
                if info.st_uid != 1000 or stat.S_IMODE(info.st_mode) != 0o700:
                    raise ValueError('private scene control directory required')
                return control
            except BaseException:
                os.close(control)
                raise
        finally: os.close(assets)

    def ensure_control(self):
        control = self.control_directory(create=True)
        os.close(control)

    def consume_status_request(self):
        control = self.control_directory()
        try:
            fd = os.open('backup-status-request', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=control)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != 1000 or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size != 7:
                    raise ValueError('private metadata request required')
                data = stream.read(17)
                after = os.fstat(stream.fileno())
            current = os.stat('backup-status-request', dir_fd=control, follow_symlinks=False)
            signature = lambda i: (i.st_dev, i.st_ino, i.st_size, i.st_mtime_ns, i.st_ctime_ns)
            if data != b'status\n' or signature(info) != signature(after) or signature(info) != signature(current) or not 0 <= time.time()-info.st_mtime <= 30:
                raise ValueError('fresh unchanged metadata request required')
            os.unlink('backup-status-request', dir_fd=control)
        finally: os.close(control)

    def record(self,name):
        path=self.state/(name+'.json')
        try:return json.loads(storage.private_read(path),object_pairs_hook=bundle.unique)
        except FileNotFoundError:return None

    def save(self,name,value):
        atomic(self.state/(name+'.json'),(json.dumps(value,sort_keys=True)+'\n').encode())

    def operation(self):
        value=self.record('operation')
        if value is None:return None
        if not isinstance(value,dict) or set(value)!={'phase','active','slideshow','checkpoint','action','nextSlideshow'} or value['phase'] not in {'stopping','backing-up','preparing-restore','restoring','resuming','data-committed','rollback-committed','complete','recovered'} or value['action'] not in {'backup','restore'}:
            raise ValueError('fixed operation journal required')
        if not isinstance(value['active'],list) or len(value['active'])!=len(set(value['active'])) or any(u not in UNITS for u in value['active']):
            raise ValueError('fixed operation service inventory required')
        if value['checkpoint'] is not None and not CHECKPOINT.fullmatch(value['checkpoint']):
            raise ValueError('checkpoint identifier required')
        settings('slideshow.json',json.dumps(value['slideshow']).encode())
        if value['nextSlideshow'] is not None:settings('slideshow.json',json.dumps(value['nextSlideshow']).encode())
        return value

    def save_operation(self,value):self.save('operation',value)
    def preview(self):return self.record('preview')
    def save_preview(self,value):self.save('preview',value)
    def monotonic(self):return time.monotonic()
    def boot_id(self):return (self.root/'proc/sys/kernel/random/boot_id').read_text().strip()

    def publish(self,state,message,**fields):
        last=fields.pop('last',None) or self.record('last-backup')
        safe_last={k:last[k] for k in ('createdAt','photoCount') if k in last} if last else None
        public={'schema':1,'state':state,'message':message,'observedAt':int(time.time()),'last':safe_last,
                'preview':fields.get('preview')}
        try:
            storage.configuration(self.root/'etc/steve-backup-drive.json');public['enrolled']=True
        except (OSError,ValueError):public['enrolled']=False
        control = self.control_directory()
        temporary = '.backup-status-'+secrets.token_hex(12)
        try:
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o644, dir_fd=control)
            with os.fdopen(fd, 'wb') as out:
                os.fchmod(out.fileno(), 0o644)
                out.write((json.dumps(public)+'\n').encode()); out.flush(); os.fsync(out.fileno())
            os.rename(temporary, 'backup-status.json', src_dir_fd=control, dst_dir_fd=control)
            os.fsync(control)
        finally:
            try: os.unlink(temporary, dir_fd=control)
            except FileNotFoundError: pass
            os.close(control)
        return public

    def status(self):
        try:
            config=storage.configuration(self.root/'etc/steve-backup-drive.json')
            storage.device(config)
            return self.publish('ready','Backup drive connected. Ready for backup or restore.')
        except FileNotFoundError:
            return self.publish('unavailable','Connect the enrolled backup drive, or set up a backup drive first.')
        except (OSError,ValueError,subprocess.SubprocessError):
            return self.publish('unavailable','Backup drive unavailable. Existing backups have not been changed.')

    def mounted(self):
        if self.volume is None:
            config=storage.configuration(self.root/'etc/steve-backup-drive.json')
            self.volume=storage.ensure_mounted(config)
        # Recheck the actual mount/device before every file operation stage.
        storage.admitted_mount(storage.configuration(self.root/'etc/steve-backup-drive.json'))
        directory(self.volume)
        return self.volume

    def state_of(self,unit):
        return storage.run('/usr/bin/systemctl','show',unit,'--property=ActiveState','--value').stdout.strip()

    def admit_operation(self,action):
        for unit in ('steve-wifi-session.service','steve-upload-wifi.service','steve-network-reset.service','steve-backup.service'):
            if self.state_of(unit) not in ('inactive','failed'):raise ValueError('another appliance operation is active')
        if any(self.state_of(u)!='active' for u in UNITS[:3]):raise ValueError('working appliance required')
        self.mounted()
        from steve5150.frameos_control import get_frameos_status
        current=get_frameos_status(self.frame)
        slideshow=settings('slideshow.json',json.dumps({'interval':current['slideshowInterval'],
                    'imageOrder':current['imageOrder'] or 'alphabetical'}).encode())
        candidates=UNITS if action=='restore' else BACKUP_WRITERS
        return [u for u in candidates if self.state_of(u)=='active'],slideshow

    def stop(self,units):
        if any(u not in UNITS for u in units):raise ValueError('fixed services required')
        if units:storage.run('/usr/bin/systemctl','stop',*units)

    def start(self,units):
        if any(u not in UNITS for u in units):raise ValueError('fixed services required')
        if units:storage.run('/usr/bin/systemctl','start',*units)
        if any(self.state_of(u)!='active' for u in units if u!='steve-display-schedule.service'):raise ValueError('service recovery pending')

    def public_identity(self):
        crt=self.root/(CA_BASE+'root.crt')
        # Public certs/host keys have 0644 or 0600 modes; never print their data.
        cert=data_file(crt,owner=1000,public=True)
        pub_path=self.root/SSH_PUBLIC
        fd=os.open(pub_path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as stream:
            i=os.fstat(stream.fileno())
            if not stat.S_ISREG(i.st_mode) or i.st_uid!=0 or i.st_mode&0o022 or i.st_nlink!=1 or i.st_size>4096:raise ValueError('host public key metadata')
            pub=stream.read(4097).decode().strip()
        return {'caSha256':hashlib.sha256(cert).hexdigest(),'sshPublicKey':public_key(pub)}

    def hostname(self):
        value=(self.root/'etc/hostname').read_text().strip()
        if not re.fullmatch('[a-z](?:[a-z0-9-]{0,30}[a-z0-9])?',value):raise ValueError('hostname required')
        return value

    def sources(self,slideshow):
        raw,selection=identity_snapshot(self.root)
        sources={'identity.json':raw,'identity-selection.json':json.dumps(selection).encode(),
                 'settings/slideshow.json':json.dumps(slideshow).encode()}
        for name,default in [('display_schedule.json',None),('weather_settings.json',None),('startup_splash.json',{'enabled':True})]:
            content=data_file(self.app/name,optional=True)
            if content is None:
                if name=='display_schedule.json':
                    from steve5150.display_schedule import DisplaySchedule
                    s=DisplaySchedule();value={'enabled':s.enabled,'timezone':s.timezone,'wakeTime':s.wake_time,'sleepTime':s.sleep_time}
                elif name=='weather_settings.json':
                    from steve5150.weather import WeatherSettings
                    value=asdict(WeatherSettings())
                else:value=default
                content=json.dumps(value).encode()
            sources['settings/'+name]=json.dumps(settings(name,content),sort_keys=True).encode()
        for index,path in enumerate(self.assets.iterdir()):
            if index>=50000:raise ValueError('photo inventory limit')
            if path.name.startswith('.') or path.suffix.lower() not in {'.jpg','.jpeg','.png','.heic','.heif'}:continue
            i=path.lstat()
            if not stat.S_ISREG(i.st_mode) or i.st_nlink!=1 or i.st_uid!=1000 or i.st_mode&0o077:
                raise ValueError('private regular photo required')
            bundle.limit('photos/'+path.name);sources['photos/'+path.name]=path
        for name,path,owner in [('config.env','srv/frameos/steve5150/config.env',1000),
                                ('frame.json','srv/frameos/state/frameos/frame.json',1000),
                                ('authorized_keys','home/sonic/.ssh/authorized_keys',1000)]:
            sources['recovery/'+name]=data_file(self.root/path,owner=owner)
        baseline=self.root/'var/lib/steve-network-reset/baseline-settings'
        if baseline.exists():
            import importlib.util
            import sys
            module_path=self.root/'usr/local/libexec/steve-network-recovery/backup_export.py'
            sys.path.insert(0,str(module_path.parent))
            spec=importlib.util.spec_from_file_location('steve_backup_network_export',module_path)
            exporter=importlib.util.module_from_spec(spec);spec.loader.exec_module(exporter)
            target=self.state/'network-baseline.tar'
            exporter.export(baseline.parent,target,0,0)
            sources['recovery/network-baseline.tar']=data_file(target,owner=0,cap=8*1024**2)
        return sources

    @staticmethod
    def require_space(path,needed):
        usage=os.statvfs(path)
        if needed+64*1024**2 > usage.f_bavail*usage.f_frsize:
            raise ValueError('not enough free space for verified recovery')

    def capture(self,slideshow):
        snapshots=directory(self.mounted()/'snapshots')
        name='backup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4)+'.tar'
        sources=self.sources(slideshow)
        needed=sum(len(v) if isinstance(v,bytes) else v.stat().st_size for v in sources.values())
        self.require_space(snapshots,needed)
        result=bundle.create(snapshots/name,sources)
        atomic(snapshots/(name+'.sha256'),(result['sha256']+'\n').encode())
        self.save('last-backup',{**result,'archive':name})
        return result

    def selected(self,selection):
        if not isinstance(selection,dict) or not ARCHIVE.fullmatch(selection.get('archive','')) or not re.fullmatch('[0-9a-f]{64}',selection.get('sha256','')):
            raise ValueError('fixed backup selection required')
        path=directory(self.mounted()/'snapshots')/selection['archive']
        if storage.private_read(path.with_name(path.name+'.sha256'),cap=65).decode()!=selection['sha256']+'\n':
            raise ValueError('selected archive receipt mismatch')
        return path

    def latest_verified(self, create_directories=True):
        snapshots=self.mounted()/'snapshots'
        if not create_directories and not snapshots.exists():
            raise ValueError('existing backup snapshots required for reenrollment')
        snapshots=directory(snapshots)
        names=[]
        for index,path in enumerate(snapshots.iterdir()):
            if index>=1024:raise ValueError('backup inventory needs review')
            if ARCHIVE.fullmatch(path.name) and path.with_name(path.name+'.sha256').is_file():names.append(path.name)
        if not names:raise ValueError('no verified backup available')
        name=max(names)
        sha=storage.private_read(snapshots/(name+'.sha256'),cap=65).decode().strip()
        selection={'archive':name,'sha256':sha}
        result=admit(self.selected(selection),sha,self.public_identity(),[],self.hostname())
        return {**selection,**{k:result['summary'][k] for k in ('createdAt','photoCount')}}

    def new_checkpoint(self):
        parent=directory(self.mounted()/'checkpoints')
        name=secrets.token_hex(16);directory(parent/name)
        return name

    def checkpoint(self,name):
        if not isinstance(name,str) or not CHECKPOINT.fullmatch(name):raise ValueError('fixed checkpoint required')
        return directory(directory(self.mounted()/'checkpoints')/name)

    def roots(self):return {'photos':self.assets,'settings':self.app}

    def prepare_restore(self,checkpoint,selection,slideshow):
        target=self.checkpoint(checkpoint)
        current_raw,current_selection=identity_snapshot(self.root)
        current=json.loads(current_raw)['credentials']
        path=self.selected(selection)
        admitted=admit(path,selection['sha256'],current_selection,current,self.hostname())
        # Preserve a standalone verified recovery bundle as well as file preimages.
        self.require_space(self.assets,sum(v['bytes'] for v in admitted['photos'].values()))
        before_sources=self.sources(slideshow)
        before_bytes=sum(len(v) if isinstance(v,bytes) else v.stat().st_size for v in before_sources.values())
        self.require_space(target,before_bytes*2+sum(v['bytes'] for v in admitted['photos'].values())*3)
        bundle.create(target/'before.tar',before_sources)
        atomic(target/'slideshow-before.json',json.dumps(slideshow).encode())
        next_slide=admitted['settings']['slideshow.json']
        atomic(target/'slideshow-after.json',json.dumps(next_slide).encode())
        plan={}
        with tarfile.open(path,'r:') as archive:
            for index,(name,expected) in enumerate(admitted['photos'].items()):
                output=target/('input-'+str(index))
                with archive.extractfile(name) as stream:
                    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                    with os.fdopen(fd,'wb') as out:
                        sha=hashlib.sha256();size=0
                        for block in iter(lambda:stream.read(1024**2),b''):
                            sha.update(block);size+=len(block);out.write(block)
                        out.flush();os.fsync(out.fileno())
                if size!=expected['bytes'] or sha.hexdigest()!=expected['sha256']:raise ValueError('restore input changed')
                plan[name]=output
        for path in self.assets.iterdir():
            if not path.name.startswith('.') and path.suffix.lower() in {'.jpg','.jpeg','.png','.heic','.heif'}:
                key='photos/'+path.name
                if key not in plan:plan[key]=None
        for name,value in admitted['settings'].items():plan['settings/'+name]=json.dumps(value,sort_keys=True).encode()
        plan['database/steve5150.sqlite3']=database_bytes(self.root,admitted['credentials'])
        transaction=Transaction(self.roots(),target)
        try:transaction.prepare(plan)
        finally:transaction.close()
        atomic(target/'summary.json',json.dumps(admitted['summary']).encode())

    def apply_restore(self,checkpoint):
        target=self.checkpoint(checkpoint);transaction=Transaction(self.roots(),target)
        try:transaction.apply()
        finally:transaction.close()
        return json.loads(storage.private_read(target/'summary.json')),json.loads(storage.private_read(target/'slideshow-after.json'))

    def rollback(self,checkpoint):
        target=self.checkpoint(checkpoint)
        if not (target/'journal.json').exists():return  # No live data write precedes the journal.
        transaction=Transaction(self.roots(),target)
        try:transaction.recover(force=True)
        finally:transaction.close()

    def pending_slideshow(self,value):self.save('pending-slideshow',value)

    def apply_pending_slideshow(self):
        value=self.record('pending-slideshow')
        if value is None:return
        value=settings('slideshow.json',json.dumps(value).encode())
        from steve5150.frameos_control import get_frameos_status,set_slideshow_interval,set_slideshow_order,FrameOSControlError
        # systemd's active state precedes FrameOS's HTTP/state readiness. Poll
        # only reads before sending settings; retain the pending record on timeout.
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            try:
                if get_frameos_status(self.frame)['slideshowInterval'] is not None:break
            except FrameOSControlError:
                pass
            time.sleep(0.2)
        else:raise FrameOSControlError('FrameOS startup did not become ready for restored slideshow')
        set_slideshow_interval(self.frame,value['interval'])
        if 'imageOrder' in value:set_slideshow_order(self.frame,value['imageOrder'])
        (self.state/'pending-slideshow.json').unlink(missing_ok=True)
        fd=os.open(self.state,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
