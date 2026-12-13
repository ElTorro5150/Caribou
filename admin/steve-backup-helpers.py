"""Snapshot only fixed root-owned recovery code; no commands or caller paths."""
import hashlib,importlib.util,io,json,os,pwd,stat,sys,tarfile,tempfile,time
from pathlib import Path
DEST=Path('/var/lib/steve-backup-helpers')
NAMES=('steve-display-schedule.py','steve-brightness','steve-system-control.py','steve-system-broker.py','steve-backup.py','steve-backup-helpers.py','steve-portal-probe.py','steve-portal-touch-test.py','steve-portal-touch-launcher.py','steve-wifi-button-request.py','steve-display-management/display_control.py','steve-wifi-pilot/chooser.py','steve-wifi-pilot/network_transaction.py','steve-wifi-pilot/wifi_flow.py','steve-wifi-pilot/verify-network-recovery.py','steve-wifi-pilot/wifi-launcher.py','steve-wifi-pilot/idle_timer.py','steve-wifi-pilot/display-recovery.py')
CLEAN_NAMES=('steve-display-schedule.py','steve-brightness','steve-system-control.py',
             'steve-system-broker.py','steve-backup.py','steve-backup-helpers.py',
             'steve-display-management/display_control.py',
             *('steve-wifi-pilot/'+name for name in ('chooser.py','network_transaction.py',
               'wifi_flow.py','idle_timer.py','display_ready.py','wifi-launcher.py',
               'display-recovery.py','consume_wifi_request.py','wifi_request.py')))
PORTAL_NAMES=('renderer.py','browser_policy.py','proxy_transport.py','browser_bridge.py',
 'display_sandbox.py','display_exec.py','physical_guard.py','physical_probe.py',
 'controller_lease.py','selected_session.py','kernel_addresses.py','wifi_dns.py',
 'broker_server.py','broker_main.py','broker_entry.py','stable_manager.py','handoff_state.py',
 'native_controller.py','page_session.py','session_display.py','session_supervisor.py','portal_flow.py',
 'network_transaction.py','idle_timer.py','display_ready.py','chooser.py','recovery_network.py','reset_client.py','renderer-files.json')
UPLOAD_NAMES=('model.py','manager.py','session_manager.py','session_lifecycle.py','probe.py','worker.py',
 'client.py','connection_card.py','ui.py','vendor/__init__.py','vendor/qrcodegen.py','vendor/PROVENANCE.json')

def fixed_targets(root=Path('/')):
    marker=root/'usr/lib/steve-firstboot/installation.json'
    if marker.is_symlink():raise ValueError('unsafe clean installation marker')
    clean=marker.exists()
    if clean and not marker.is_file():raise ValueError('unsafe clean installation marker')
    names=CLEAN_NAMES if clean else NAMES
    targets=[('helpers/'+name,root/'usr/local/libexec'/name) for name in names]
    targets += [('services/'+name,root/'etc/systemd/system'/name) for name in (
        'frameos.service.d/steve-wifi-display.conf','getty@tty1.service.d/steve-wifi-display.conf')]
    if clean:
        targets += [('services/'+name,root/'etc/systemd/system'/name) for name in (
            'steve-wifi-button.service','steve-wifi-button.path','steve-wifi-session.service',
            'steve-wifi-session.service.d/steve-firstboot.conf')]
    storage_guard=root/'usr/local/libexec/steve-backup-storage-guard.py'
    if clean and (storage_guard.exists() or storage_guard.is_symlink()):
        targets.append(('helpers/steve-backup-storage-guard.py',storage_guard))
        targets += [('services/'+name,root/'etc/systemd/system'/name) for name in (
            'mnt-frameos.mount','srv-frameos-steve5150-backups.mount')]
    touch_listener=root/'usr/local/libexec/steve-touch-wake.py'
    if clean and (touch_listener.exists() or touch_listener.is_symlink()):
        targets += [('helpers/'+name,root/'usr/local/libexec'/name) for name in (
            'steve-touch-wake.py','steve-touch-schedule.py','steve-display-management/touch_wake.py')]
        targets += [('services/'+name,root/'etc/systemd/system'/name) for name in (
            'steve-touch-wake.service','steve-touch-wake.path','steve-display-schedule.service.d/steve-touch-schedule.conf')]
    network_reset=root/'usr/local/libexec/steve-network-recovery/reset_control.py'
    if clean and (network_reset.exists() or network_reset.is_symlink()):
        targets += [('helpers/steve-network-recovery/'+name,root/'usr/local/libexec/steve-network-recovery'/name) for name in ('reset_control.py','settings_store.py','backup_export.py')]
        targets += [('helpers/steve-wifi-pilot/'+name,root/'usr/local/libexec/steve-wifi-pilot'/name) for name in ('chooser-recovery.py','wifi-recovery-launcher.py','recovery_network.py','reset_client.py')]
        targets += [('services/'+name,root/'etc/systemd/system'/name) for name in ('steve-network-reset.service','steve-network-reset-boot.service','steve-wifi-session.service.d/steve-network-recovery.conf',
            'NetworkManager.service.d/steve-network-reset.conf','networking.service.d/steve-network-reset.conf','wpa_supplicant.service.d/steve-network-reset.conf')]
    portal=root/'usr/local/libexec/steve-network-portal/session_supervisor.py'
    if clean and (portal.exists() or portal.is_symlink()):
        targets += [('helpers/steve-network-portal/'+name,root/'usr/local/libexec/steve-network-portal'/name) for name in PORTAL_NAMES]
        targets += [('services/'+name,root/'etc/systemd/system'/name) for name in (
            'steve-portal-broker.service','steve-portal-broker.socket','steve-wifi-session.service.d/zz-steve-portal.conf')]
        targets += [('configuration/xorg.conf',root/'etc/X11/xorg.conf'),
            ('configuration/20-steve-portal-connectivity.conf',root/'usr/lib/NetworkManager/conf.d/20-steve-portal-connectivity.conf'),
            ('markers/steve-portal-install-v1/installed',root/'var/lib/steve-portal-install-v1/installed')]
    upload=root/'usr/local/libexec/steve-upload-wifi/worker.py'
    if clean and (upload.exists() or upload.is_symlink()):
        targets += [('helpers/steve-upload-wifi/'+name,root/'usr/local/libexec/steve-upload-wifi'/name) for name in UPLOAD_NAMES]
        targets += [('services/'+name,root/'etc/systemd/system'/name) for name in (
            'steve-upload-wifi.service','steve-upload-wifi.socket','steve-network-reset.service.d/upload-wifi.conf')]
    return targets
def snapshot(targets,destination,uid,gid,expected_owner=0):
    if destination.is_symlink():raise ValueError('unsafe destination')
    inventory={};payload={}
    for name,path in targets:
        if path.is_symlink():raise ValueError('symlink helper')
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=expected_owner or info.st_mode & 0o022 or info.st_nlink!=1 or info.st_size>2*1024**2:raise ValueError('unsafe helper')
            data=b''
            while len(data)<=2*1024**2:
                chunk=os.read(fd,65536)
                if not chunk:break
                data+=chunk
            after=os.fstat(fd)
            if len(data)!=info.st_size or after.st_mtime_ns!=info.st_mtime_ns:raise ValueError('helper changed')
            payload[name]=data;inventory[name]={'sha256':hashlib.sha256(data).hexdigest(),'mode':info.st_mode & 0o777}
        finally:os.close(fd)
    fd,temporary=tempfile.mkstemp(prefix='.helpers-',dir=destination)
    try:
        with os.fdopen(fd,'w+b') as output:
            with tarfile.open(fileobj=output,mode='w') as bundle:
                for name,data in [*payload.items(),('manifest.json',json.dumps({'version':1,'files':inventory}).encode())]:
                    member=tarfile.TarInfo(name);member.size=len(data);member.mode=0o600;bundle.addfile(member,io.BytesIO(data))
            output.flush();os.fsync(output.fileno());os.fchmod(output.fileno(),0o600);os.fchown(output.fileno(),uid,gid)
        os.replace(temporary,destination/'helpers.tar')
        directory=os.open(destination,os.O_RDONLY)
        try:os.fsync(directory)
        finally:os.close(directory)
    finally:
        if os.path.exists(temporary):os.unlink(temporary)
def main():
    if os.geteuid()!=0:raise PermissionError('root_required')
    user=pwd.getpwnam('sonic')
    targets=fixed_targets()
    snapshot(targets,DEST,user.pw_uid,user.pw_gid)
    exporter=Path('/usr/local/libexec/steve-network-recovery/backup_export.py')
    if exporter.exists() or exporter.is_symlink():
        info=exporter.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o022:raise ValueError('trusted-network-exporter-required')
        sys.path.insert(0,str(exporter.parent))
        spec=importlib.util.spec_from_file_location('private_network_baseline_export',exporter)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        module.export(Path('/var/lib/steve-network-reset'),DEST/'network-baseline.tar',user.pw_uid,user.pw_gid)
    print('PASS: fixed recovery helpers privately staged')
if __name__=='__main__':main()
