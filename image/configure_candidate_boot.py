"""Configure an offline, unprovisioned candidate; never starts any service.

Only main identifies the disposable public-image builder. configure() also supports
an isolated overlay rehearsal using the same root tree and unmodified code.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

ENABLED={
 'multi-user.target.wants/steve-firstboot.service':'/etc/systemd/system/steve-firstboot.service',
 'multi-user.target.wants/frameos.service':'/etc/systemd/system/frameos.service',
 'multi-user.target.wants/steve5150-app.service':'/etc/systemd/system/steve5150-app.service',
 'multi-user.target.wants/steve5150-caddy.service':'/etc/systemd/system/steve5150-caddy.service',
 'multi-user.target.wants/steve-system-control.socket':'/etc/systemd/system/steve-system-control.socket',
 'multi-user.target.wants/steve-startup-splash.service':'/etc/systemd/system/steve-startup-splash.service',
 'multi-user.target.wants/avahi-daemon.service':'/lib/systemd/system/avahi-daemon.service',
 'multi-user.target.wants/ssh.service':'/lib/systemd/system/ssh.service',
 'timers.target.wants/steve-display-schedule.timer':'/etc/systemd/system/steve-display-schedule.timer',
 'multi-user.target.wants/steve-display-control.path':'/etc/systemd/system/steve-display-control.path',
 'ssh.service':None,
 'sshd.service':'/lib/systemd/system/ssh.service',
 'ssh.socket':'/dev/null',
 'dbus-org.freedesktop.Avahi.service':'/lib/systemd/system/avahi-daemon.service',
 'multi-user.target.wants/ModemManager.service':None,
 'dbus-org.freedesktop.ModemManager1.service':'/dev/null',
}

def configure(root,source):
 root=Path(root);source=Path(source)
 if os.geteuid()!=0:raise ValueError('root-required')
 receipt=root/'etc/steve-appliance-stage.json';saved=receipt.read_bytes();inventory=json.loads(saved)
 final=root/'etc/steve-candidate-boot.json'
 if final.exists():raise ValueError('candidate-already-configured')
 for name in ('var/lib/steve-firstboot/complete.json','var/lib/steve-firstboot/transaction.json','usr/lib/steve-firstboot/installation.json','srv/frameos/state/frameos/frame.json','run/steve-provisioned'):
  if (root/name).exists() or (root/name).is_symlink():raise ValueError('unprovisioned-candidate-required')
 for name in ('ssh.service','sshd.service','tailscaled.service'):
  p=root/'etc/systemd/system'/name
  if not p.is_symlink() or os.readlink(p)!='/dev/null':raise ValueError('expected-initial-service-mask')
 sys.path.insert(0,str(source/'image'))
 import firstboot_consumer as consumer
 from firstboot_files import Files,record
 tree=Files(root);before={};link_before={};newdirs=[]
 try:
  for name,expected in inventory['artifacts'].items():
   directory,leaf=tree.parent(name)
   try:
    fd=os.open(leaf,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=directory)
    try:
     info=os.fstat(fd)
     if info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o022:raise ValueError('unsafe-stage-artifact')
     with os.fdopen(os.dup(fd),'rb') as inp:digest=hashlib.file_digest(inp,'sha256').hexdigest()
     if digest!=expected:raise ValueError('stage-artifact-drift')
    finally:os.close(fd)
   finally:os.close(directory)
  changes={'usr/lib/steve-firstboot/firstboot_consumer.py':(source/'image/firstboot_consumer.py').read_bytes()}
  for unit in consumer.GATED_UNITS:
   changes['etc/systemd/system/'+unit+'.service.d/steve-firstboot.conf']=consumer.GATE_BYTES
  # Socket activation is also dependency gated, before any broker can be spawned.
  changes['etc/systemd/system/steve-system-control.socket.d/steve-firstboot.conf']=(source/'image/steve-system-control-firstboot.conf').read_bytes()
  for name,data in changes.items():
   parent=root/Path(name).parent
   if not parent.exists():parent.mkdir();newdirs.append(parent)
   before[name]=tree.read(name)
   tree.write(name,record(data,mode=0o644));inventory['artifacts'][name]=hashlib.sha256(data).hexdigest()
  # Exact manifest includes static modules, root controls, templates and binaries.
  files=dict(inventory['artifacts'])
  for name in consumer.REQUIRED-files.keys():
   p=root/name
   if p.is_symlink() or p.stat().st_uid!=0 or p.stat().st_mode&0o022 or p.stat().st_nlink!=1:raise ValueError('unsafe-required-artifact')
   with p.open('rb') as inp:files[name]=hashlib.file_digest(inp,'sha256').hexdigest()
  manifest={'schema':1,'files':files}
  before[consumer.MANIFEST]=None
  tree.write(consumer.MANIFEST,record((json.dumps(manifest,sort_keys=True)+'\n').encode()))
  consumer.verify_installation(tree)
  for name,target in ENABLED.items():
   p=root/'etc/systemd/system'/name
   if p.exists() and not p.is_symlink():raise ValueError('unexpected-nonlink-activation-path')
   link_before[p]=os.readlink(p) if p.is_symlink() else None
   if p.is_symlink():p.unlink()
   if target is not None:p.symlink_to(target)
  subprocess.run(['systemd-analyze','--man=no','--root='+str(root),'verify','steve-firstboot.service','NetworkManager.service','networking.service','wpa_supplicant.service','ssh.service','avahi-daemon.service','frameos.service','steve5150-app.service','steve5150-caddy.service','steve-system-control.socket','steve-display-schedule.timer','steve-startup-splash.service'],check=True)
  receipt.write_text(json.dumps(inventory,indent=2)+'\n')
  result={'schema':1,'candidateBootConfigured':True,'ownerProvisioned':False,'hardwareBootTested':False,'imageReady':False,'manifestFiles':len(files),'backupTimerEnabled':False}
  final.write_text(json.dumps(result,indent=2)+'\n');os.chmod(final,0o644)
  subprocess.run(['sync','-f',str(root)],check=True)
  return result
 except BaseException:
  final.unlink(missing_ok=True);receipt.write_bytes(saved)
  for p,target in reversed(list(link_before.items())):
   if p.is_symlink():p.unlink()
   if target is not None:p.symlink_to(target)
  for name,value in reversed(list(before.items())):tree.write(name,value)
  for p in reversed(newdirs):p.rmdir()
  raise
 finally:tree.close()

def main():
 if socket.gethostname()!='steve-image-build':raise ValueError('identified-disposable-builder-required')
 root=Path('/mnt/candidate')
 def out(*args):return subprocess.check_output(args,text=True).strip()
 if out('findmnt','-nro','SOURCE',str(root))!='/dev/vdc' or out('blockdev','--getsize64','/dev/vdc')!='4294967296' or out('blockdev','--getro','/dev/vdb')!='1':raise ValueError('public-build-device-identity-required')
 print(json.dumps(configure(root,sys.argv[1]),sort_keys=True))

if __name__=='__main__':main()
