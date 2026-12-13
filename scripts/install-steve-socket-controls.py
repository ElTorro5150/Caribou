"""Fresh-install socket controls. Refuses existing installations; no sudoers rules."""
import argparse,hashlib,json,os,stat,subprocess
from pathlib import Path
MATERIALS={'steve-system-control.py': '927684f7fad24d4e0751ae788ed4b017a0a6ab3f821ed1f1b76e2bb335b471e8', 'steve-system-broker.py': '99e5516264d2f29faf7892c882848b09a76b4ab0b4766b0c4d952326b51f26bd', 'steve-system-control.socket': '592f5b34d586774d37f19999f037df07bda114cb16fca71736d2ccda84dd88a7', 'steve-system-control@.service': 'f0952e58ce416f03f03a7c2dc5a44f8c2174b23b6529685ffc8246dafd32dd4f'}
DESTINATIONS={'steve-system-control.py':'/usr/local/libexec/steve-system-control.py','steve-system-broker.py':'/usr/local/libexec/steve-system-broker.py','steve-system-control.socket':'/etc/systemd/system/steve-system-control.socket','steve-system-control@.service':'/etc/systemd/system/steve-system-control@.service'}

def install(source):
 if os.geteuid()!=0:raise PermissionError('root_required')
 source=Path(source);contents={}
 libexec=Path('/usr/local/libexec')
 if not libexec.exists():
  for parent in libexec.parents:
   info=parent.lstat()
   if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise PermissionError('unsafe_destination_parent')
  libexec.mkdir(mode=0o755)
 for name,expected in MATERIALS.items():
  content=(source/name).read_bytes()
  if hashlib.sha256(content).hexdigest()!=expected:raise ValueError('source_manifest_mismatch')
  contents[name]=content
 marker=Path('/etc/steve-system-control.json');state=Path('/var/lib/steve-system-control')
 targets=[Path(value) for value in DESTINATIONS.values()]+[marker,state]
 for target in targets:
  if target.exists() or target.is_symlink():raise FileExistsError('existing_installation_refused')
  for parent in target.parents:
   info=parent.lstat()
   if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise PermissionError('unsafe_destination_parent')
 created=[]
 def write(path,data):
  fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644);created.append(path)
  with os.fdopen(fd,'wb') as target:target.write(data);target.flush();os.fsync(target.fileno())
 try:
  state.mkdir(mode=0o700);created.append(state)
  for name,target in DESTINATIONS.items():write(Path(target),contents[name])
  for action in ('restart-frameos','restart-uploader','reboot','shutdown'):
   result=subprocess.run(['/usr/bin/python3','-I','-B',DESTINATIONS['steve-system-control.py'],action,'--dry-run'],capture_output=True,text=True,timeout=5,check=True)
   if json.loads(result.stdout).get('dryRun') is not True:raise ValueError('dry_run_failed')
  subprocess.run(['systemd-analyze','verify',DESTINATIONS['steve-system-control.socket'],DESTINATIONS['steve-system-control@.service']],capture_output=True,timeout=10,check=True)
  subprocess.run(['systemctl','daemon-reload'],check=True)
  subprocess.run(['systemctl','enable','--now','steve-system-control.socket'],check=True)
  write(marker,json.dumps({'version':3,'transport':'unix-socket','helperSha256':MATERIALS['steve-system-control.py'],'brokerSha256':MATERIALS['steve-system-broker.py']},sort_keys=True).encode())
  print('PASS: fresh socket controls installed; no power/restart action or sudoers changes')
 except Exception:
  subprocess.run(['systemctl','disable','--now','steve-system-control.socket'],capture_output=True)
  for path in reversed(created):
   if path==state:path.rmdir()
   else:path.unlink(missing_ok=True)
  subprocess.run(['systemctl','daemon-reload'],check=True)
  raise

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--source-dir',required=True);args=parser.parse_args()
 install(args.source_dir)
