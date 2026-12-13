"""Remove build-only state from a public, unprovisioned offline candidate.

Use only after all package/runtime assembly. Final distribution still requires a
fresh filesystem copy: deleting public factory/build data is not free-space proof.
"""
import hashlib,json,os,shutil,socket,subprocess
from pathlib import Path

CACHE_DIRS=('var/cache','var/lib/apt/lists','var/log','tmp','var/tmp')
REMOVED_FILES=('usr/sbin/policy-rc.d','etc/pip.conf','etc/shadow-','etc/gshadow-','etc/passwd-','etc/group-','etc/security/opasswd','var/lib/systemd/random-seed','etc/ssl/private/ssl-cert-snakeoil.key','etc/ssl/certs/ssl-cert-snakeoil.pem')

def cleanup(root):
 root=Path(root)
 if os.geteuid()!=0:raise ValueError('root-required')
 receipt=root/'etc/steve-candidate-boot.json'
 if json.loads(receipt.read_bytes()).get('candidateBootConfigured') is not True:raise ValueError('configured-candidate-required')
 for name in ('var/lib/steve-firstboot/complete.json','var/lib/steve-firstboot/transaction.json','srv/frameos/state/frameos/frame.json'):
  if (root/name).exists() or (root/name).is_symlink():raise ValueError('unprovisioned-candidate-required')
 def safe(name):
  p=root/name
  for parent in (*reversed(p.parents),p):
   if parent==root.parent or root not in parent.parents and parent!=root:continue
   if parent.is_symlink():raise ValueError('unexpected-cleanup-symlink')
  return p
 # Validate every directory before removing a single entry.
 for name in CACHE_DIRS:
  p=safe(name)
  if not p.is_dir() or p.stat().st_uid!=0:raise ValueError('unsafe-cache-directory')
 for name in REMOVED_FILES:
  p=safe(name)
  if p.exists() and (not p.is_file() or p.stat().st_uid!=0):raise ValueError('unsafe-build-file')
 policy=safe('usr/sbin/policy-rc.d')
 if policy.read_bytes()!=b'#!/bin/sh\nexit 101\n':raise ValueError('unexpected-build-policy')
 for p in (root/'etc/ssh').glob('ssh_host_*'):
  if p.exists() or p.is_symlink():raise ValueError('unexpected-host-identity')
 if any((root/'var/lib/tailscale').iterdir()):raise ValueError('unexpected-tailnet-state')
 # No owner input was ever provided. Reject rather than silently delete a PSK.
 wpa=root/'etc/wpa_supplicant/wpa_supplicant.conf'
 if wpa.exists() and any(token in wpa.read_bytes().lower() for token in (b'network=',b'psk=',b'ssid=')):
  raise ValueError('unexpected-wifi-profile')
 counts={}
 for name in CACHE_DIRS:
  p=safe(name);entries=list(p.iterdir());counts[name]=len(entries)
  for child in entries:
   if child.is_symlink() or not child.is_dir():child.unlink()
   else:shutil.rmtree(child)
 for name in REMOVED_FILES:safe(name).unlink(missing_ok=True)
 # NetworkManager owns the per-boot resolver; discard the builder NAT resolver.
 resolver=root/'etc/resolv.conf'
 if resolver.is_symlink() or not resolver.is_file():raise ValueError('expected-build-resolver-file')
 resolver.unlink();resolver.symlink_to('/run/NetworkManager/resolv.conf')
 machine=safe('etc/machine-id');machine.write_bytes(b'');machine.chmod(0o644)
 dbus=root/'var/lib/dbus/machine-id'
 if dbus.is_symlink() or dbus.exists():dbus.unlink()
 dbus.symlink_to('/etc/machine-id')
 result={'schema':1,'buildStateRemoved':True,'identityGenerated':False,'imageReady':False,'removedCacheEntryCounts':counts,'freshFilesystemStillRequired':True}
 (root/'etc/steve-build-cleanup.json').write_text(json.dumps(result,indent=2)+'\n')
 subprocess.run(['sync','-f',str(root)],check=True)
 return result

def main():
 if socket.gethostname()!='steve-image-build':raise ValueError('identified-disposable-builder-required')
 root=Path('/mnt/candidate')
 def out(*args):return subprocess.check_output(args,text=True).strip()
 if out('findmnt','-nro','SOURCE',str(root))!='/dev/vdc' or out('blockdev','--getsize64','/dev/vdc')!='4294967296' or out('blockdev','--getro','/dev/vdb')!='1':raise ValueError('public-build-device-identity-required')
 mounts=json.loads(out('findmnt','-J','-R',str(root)))['filesystems']
 if len(mounts)!=1 or mounts[0].get('children'):raise ValueError('unexpected-nested-candidate-mount')
 print(json.dumps(cleanup(root),sort_keys=True))

if __name__=='__main__':main()
