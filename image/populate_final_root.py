"""Repopulate a distinct fresh filesystem from the clean public candidate.

Run inside the identified disposable VM and a private mount namespace. Never a
live capture, mounted-filesystem repair or hardware boot test.
"""
import json,os,socket,subprocess,sys
from pathlib import Path

BASE=Path('/mnt/candidate')
OUTPUT=Path('/root/steve-final-rootfs-v2.img')
STATUS=Path('/root/final-rootfs-v2.status')

def run(args,**kwargs):return subprocess.run(args,check=True,**kwargs)
def out(args):return subprocess.check_output(args,text=True).strip()

DEFAULT_SCHEDULE={'enabled':False,'wakeTime':'07:30','sleepTime':'19:30','timezone':'UTC'}

def verify_blank_app_state(root):
 directory=Path(root)/'srv/frameos/state/steve5150/app'
 entries=list(directory.iterdir())
 if len(entries)!=1 or entries[0].name!='display_schedule.json':raise ValueError('unexpected-final-app-state')
 schedule=entries[0]
 if schedule.is_symlink() or not schedule.is_file() or schedule.stat().st_size>4096:raise ValueError('unsafe-default-schedule')
 if json.loads(schedule.read_bytes())!=DEFAULT_SCHEDULE:raise ValueError('unexpected-default-schedule')

def main():
 if os.geteuid()!=0 or socket.gethostname()!='steve-image-build':raise ValueError('identified-disposable-builder-required')
 if out(['findmnt','-nro','SOURCE',str(BASE)])!='/dev/vdc' or out(['blockdev','--getro','/dev/vdb'])!='1':raise ValueError('public-device-identities-required')
 for receipt,key in [('steve-candidate-boot.json','candidateBootConfigured'),('steve-build-cleanup.json','buildStateRemoved')]:
  if json.loads((BASE/'etc'/receipt).read_bytes()).get(key) is not True:raise ValueError('finished-assembly-required')
 resume=sys.argv[1:]==['--verify-existing']
 if sys.argv[1:] and not resume:raise ValueError('unexpected-arguments')
 if OUTPUT.is_symlink() or (OUTPUT.exists() and not resume):raise ValueError('existing-final-image-refused')
 if resume and (not OUTPUT.is_file() or OUTPUT.stat().st_size!=4*1024**3 or STATUS.read_text().strip()!='FAILED_FRESH_ROOT_POPULATION_NEEDS_REVIEW'):raise ValueError('failed-population-review-required')
 if (BASE/'var/lib/steve-firstboot/complete.json').exists():raise ValueError('owner-provisioned-image-refused')
 if not resume:
  if os.statvfs('/root').f_bavail*os.statvfs('/root').f_frsize<6*1024**3:raise ValueError('fresh-image-budget')
  STATUS.write_text('CREATING_DISTINCT_FRESH_FILESYSTEM\n')
  fd=os.open(OUTPUT,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
  try:os.ftruncate(fd,4*1024**3);os.fsync(fd)
  finally:os.close(fd)
  run(['mkfs.ext4','-F','-b','4096','-I','256','-m','0','-L','rootfs','-O','none,has_journal,ext_attr,filetype,extent,sparse_super,large_file,uninit_bg','-E','lazy_itable_init=0,lazy_journal_init=0',str(OUTPUT)],stdout=subprocess.DEVNULL)
 source=Path('/run/steve-final-source');dest=Path('/mnt/steve-clean-final');source.mkdir();dest.mkdir()
 source_mounted=False;dest_mounted=False
 try:
  run(['mount','--bind',str(BASE),str(source)]);source_mounted=True
  run(['mount','-o','remount,bind,ro',str(source)])
  assert 'ro' in out(['findmnt','-nro','OPTIONS',str(source)]).split(',')
  run(['mount','-o','loop,ro,noload,nodev,nosuid' if resume else 'loop,nodev,nosuid',str(OUTPUT),str(dest)]);dest_mounted=True
  if not resume:
   STATUS.write_text('POPULATING_DISTINCT_FRESH_FILESYSTEM\n')
   run(['rsync','-aHAX','--numeric-ids','--one-file-system',str(source)+'/',str(dest)+'/'])
  STATUS.write_text('VERIFYING_FRESH_FILESYSTEM_CONTENTS\n')
  changes=out(['rsync','-aHAXnci','--numeric-ids','--one-file-system',str(source)+'/',str(dest)+'/'])
  if changes:raise ValueError('final-copy-content-or-metadata-difference')
  # Content privacy gate: no active owner identities, keys, sessions or photos.
  for name in ('var/lib/steve-firstboot/complete.json','var/lib/steve-firstboot/transaction.json','srv/frameos/state/frameos/frame.json','srv/frameos/steve5150/config.env','srv/frameos/state/steve5150/app/steve5150.sqlite3','usr/sbin/policy-rc.d','etc/pip.conf'):
   if (dest/name).exists() or (dest/name).is_symlink():raise ValueError('forbidden-final-state')
  for name in ('srv/assets','var/lib/tailscale','srv/frameos/state/steve5150/caddy-data'):
   if any((dest/name).iterdir()):raise ValueError('nonempty-final-owner-state')
  verify_blank_app_state(dest)
  if (dest/'etc/machine-id').read_bytes():raise ValueError('inherited-machine-identity')
  if list((dest/'etc/ssh').glob('ssh_host_*')):raise ValueError('inherited-ssh-identity')
  for row in (dest/'etc/shadow').read_text().splitlines():
   if row.split(':')[1] not in ('!','*','!*','!!'):raise ValueError('inherited-account-password')
  run(['sync','-f',str(dest)])
 finally:
  if dest_mounted:run(['umount',str(dest)])
  if source_mounted:run(['umount',str(source)])
  dest.rmdir();source.rmdir()
 STATUS.write_text('CHECKING_UNMOUNTED_FRESH_FILESYSTEM\n')
 check=subprocess.run(['e2fsck','-fn',str(OUTPUT)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
 Path('/root/final-rootfs-v2-fsck.log').write_bytes(check.stdout)
 if check.returncode!=0:raise ValueError('final-filesystem-check-failed')
 feature_line=next(line for line in out(['tune2fs','-l',str(OUTPUT)]).splitlines() if line.startswith('Filesystem features:'))
 features=set(feature_line.split(':',1)[1].split())
 expected={'has_journal','ext_attr','filetype','extent','sparse_super','large_file','uninit_bg'}
 if features!=expected:raise ValueError('unexpected-final-filesystem-features')
 STATUS.write_text('FRESH_ROOT_POPULATED_METADATA_COMPARED_PRIVACY_GATES_FSCK_PASS_NOT_HARDWARE_BOOT\n')
 print('PASS: distinct freshly populated rootfs, exact file/metadata comparison, owner-state gates, unmounted fsck and vendor-compatible feature checks; container/free-space scan/hardware acceptance remain')

if __name__=='__main__':
 try:main()
 except BaseException:
  STATUS.write_text('FAILED_FRESH_ROOT_POPULATION_NEEDS_REVIEW\n');raise
