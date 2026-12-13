"""Select the W110-tested runtime/plugin combination in public assembly only."""
import hashlib,json,os,sys,re,stat,secrets
from pathlib import Path
PINS={
 'drivers/evdev.so':('5246c1bc4751e3dc0069d05851ffcf6e3564cbcb7d1de4aa9778a31f3833654b','e207ed93c6a6ba2418c1f49d04175cbac3a666522098b5a3774146ea48cfe186'),
 'drivers/frameBuffer.so':('18e68be454e492f85f4eb23559e21224f6c264621744e31c2f28e16172c801b0','07422647091eef7f631a4205b23c7979c25807c99e9a1e6a531480682bad904f'),
}
PREFIX='srv/frameos/releases/source-d553cc9a/'
def sha(b):return hashlib.sha256(b).hexdigest()
def read_file(tree,relative):
 directory,name=tree.parent(relative)
 limit=128*1024**2 if relative==PREFIX+'frameos' or relative.endswith('.so') else 262144
 try:
  parent=os.fstat(directory)
  assert parent.st_uid==0 and not parent.st_mode&0o022
  try:fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
  except FileNotFoundError:return None
  try:
   before=os.fstat(fd)
   assert stat.S_ISREG(before.st_mode) and before.st_uid==0 and before.st_nlink==1 and not before.st_mode&0o022 and before.st_size<=limit
   with os.fdopen(os.dup(fd),'rb') as f:data=f.read(limit+1)
   after=os.fstat(fd)
   assert len(data)==before.st_size and (before.st_ino,before.st_size,before.st_mtime_ns)==(after.st_ino,after.st_size,after.st_mtime_ns)
   return data
  finally:os.close(fd)
 finally:os.close(directory)
def write_file(tree,relative,data,mode):
 # Separate build-time ELF I/O; do not relax the provisioning journal's 256KiB bound.
 read_file(tree,relative)
 directory,name=tree.parent(relative);temporary='.steve-components-'+secrets.token_hex(12)
 try:
  fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory)
  try:
   with os.fdopen(os.dup(fd),'wb') as f:f.write(data);f.flush()
   os.fchmod(fd,mode);os.fchown(fd,0,0);os.fsync(fd)
  finally:os.close(fd)
  os.replace(temporary,name,src_dir_fd=directory,dst_dir_fd=directory);os.fsync(directory)
 finally:
  try:os.unlink(temporary,dir_fd=directory)
  except FileNotFoundError:pass
  os.close(directory)
def correct(root,lower,source_commit):
 root=Path(root);lower=Path(lower)
 assert os.geteuid()==0
 assert re.fullmatch(r"[0-9a-f]{40}",source_commit)
 sys.path.insert(0,str(root/'usr/lib/steve-firstboot'))
 import firstboot_consumer as consumer
 from firstboot_files import Files
 tree=Files(root)
 try:
  consumer.verify_installation(tree)
  assert sha(read_file(tree,PREFIX+'frameos'))=='5cd2e9594eb8e9f0af4f70f888176fb70f913ddc0b327f5ca871547f40105259'
  assert not (root/'var/lib/steve-firstboot/complete.json').exists()
  inventory=json.loads(read_file(tree,'etc/steve-appliance-stage.json'))
  manifest=json.loads(read_file(tree,'usr/lib/steve-firstboot/installation.json'))
  native=read_file(tree,PREFIX+'BUILD.json');build=json.loads(native)
  original=(lower/PREFIX/'BUILD.json').read_bytes()
  changes={}
  for name,(rebuilt,tested) in PINS.items():
   relative=PREFIX+name;old=read_file(tree,relative);source=lower/relative
   assert not source.is_symlink() and source.stat().st_uid==0 and not source.stat().st_mode&0o022
   data=source.read_bytes()
   assert sha(old)==rebuilt and sha(data)==tested and manifest['files'][relative]==rebuilt
   assert build['files'][name]==rebuilt
   changes[relative]=(data,0o755)
   build['files'][name]=tested
  build['buildProfile']='Composite: corrected startup runtime with retained hardware-tested public plugins'
  build['components']={
   'frameos':{'sourceCommit':'a3f8dadeec0301fc9779fb53b8f1c8fd6f38521c','nativeBuildManifestSha256':sha(native)},
   'drivers':{'origin':'retained-original-public-assembly','originalBuildManifestSha256':sha(original),
              'hardwareCombinationPreviouslyAccepted':'W110-W119'},
  }
  build['applianceSourceCommit']=source_commit
  build['hardwareTested']=False;build['imageReady']=False
  changes[PREFIX+'native-startup-artifact-BUILD.json']=(native,0o644)
  changes[PREFIX+'retained-driver-artifact-BUILD.json']=(original,0o644)
  changes[PREFIX+'BUILD.json']=((json.dumps(build,indent=2)+'\n').encode(),0o644)
  for name in ('native-startup-artifact-BUILD.json','retained-driver-artifact-BUILD.json'):
   assert not (root/PREFIX/name).exists()
  for relative,(data,mode) in changes.items():
   write_file(tree,relative,data,mode)
   inventory['artifacts'][relative]=sha(data);manifest['files'][relative]=sha(data)
  write_file(tree,'etc/steve-appliance-stage.json',(json.dumps(inventory,indent=2)+'\n').encode(),0o644)
  write_file(tree,'usr/lib/steve-firstboot/installation.json',(json.dumps(manifest,sort_keys=True)+'\n').encode(),0o600)
  consumer.verify_installation(tree)
  for name,(_,tested) in PINS.items():assert sha(read_file(tree,PREFIX+name))==tested
  assert sha(read_file(tree,PREFIX+'frameos'))=='5cd2e9594eb8e9f0af4f70f888176fb70f913ddc0b327f5ca871547f40105259'
  return {'state':'original-tested-public-plugins-restored-runtime-retained','sourceCommit':build['applianceSourceCommit'],
          'installationManifestVerified':True,'hardwareTested':False}
 finally:tree.close()
