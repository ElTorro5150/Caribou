"""Fixed local reset request from the trusted native controller only."""
import json,os,stat,subprocess
from pathlib import Path
STATUS=Path('/run/steve-network-reset/status.json')
INSTALLED=Path('/var/lib/steve-network-reset/installed')
def ready():
    try:
        marker=INSTALLED.lstat()
        if not stat.S_ISREG(marker.st_mode) or marker.st_uid!=0 or marker.st_nlink!=1 or stat.S_IMODE(marker.st_mode)!=0o600 or INSTALLED.read_bytes()!=b'local-network-recovery-v1\n':return False
        i=STATUS.lstat()
        if not stat.S_ISREG(i.st_mode) or i.st_uid!=0 or i.st_nlink!=1 or i.st_mode&0o022 or i.st_size>8192:return False
        value=json.loads(STATUS.read_bytes())
        return value.get('capabilityVersion')==1 and value.get('ready') is True and value.get('phase') in ('ready','complete','rolled-back')
    except (OSError,ValueError):return False
def request():
    if os.geteuid()!=0 or not ready():raise PermissionError('trusted-ready-local-recovery-required')
    subprocess.run(['/usr/bin/systemctl','--no-block','start','steve-network-reset.service'],
                   check=True,capture_output=True,timeout=5)
