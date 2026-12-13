#!/usr/bin/env python3
"""Fixed local network recovery. All credentials and rollback data stay private."""
import argparse,configparser,fcntl,json,os,re,stat,subprocess,sys,time,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import settings_store as store

STATE=Path('/var/lib/steve-network-reset')
STATUS=Path('/run/steve-network-reset/status.json')
SERVICES=('NetworkManager.service','networking.service','wpa_supplicant.service')
UUID=re.compile(r'[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}')

class Operations:
    def run(self,*args,check=True,timeout=15):
        result=subprocess.run(args,capture_output=True,text=True,timeout=timeout,
                              env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'})
        if check and result.returncode:raise ValueError('fixed-network-operation-failed')
        return result
    def device(self,interface):
        state=self.run('nmcli','-g','GENERAL.STATE','device','show',interface,check=False)
        addresses=self.run('nmcli','-g','IP4.ADDRESS','device','show',interface,check=False)
        import ipaddress
        good=False
        for value in addresses.stdout.splitlines():
            try:
                address=ipaddress.IPv4Interface(value).ip
                good=good or not(address.is_loopback or address.is_link_local or address.is_unspecified)
            except ValueError:pass
        return state.returncode==0 and state.stdout.strip().startswith('100') and good
    def wifi_uuid(self):
        value=self.run('nmcli','-g','GENERAL.CON-UUID','device','show','wlan0').stdout.strip()
        if not UUID.fullmatch(value):raise ValueError('saved-working-wifi-required')
        return value
    def stop(self):
        for service in SERVICES:
            try:self.run('systemctl','stop',service,timeout=20)
            except (ValueError,subprocess.TimeoutExpired):
                self.run('systemctl','kill','--kill-who=all','--signal=SIGKILL',service,check=False,timeout=5)
                self.run('systemctl','stop',service,timeout=10)
    def start(self,wifi_uuid=None):
        for service in reversed(SERVICES):self.run('systemctl','start',service,timeout=25)
        if wifi_uuid:
            self.run('nmcli','networking','on')
            self.run('nmcli','radio','wifi','on')
            self.run('nmcli','device','set','wlan0','managed','yes')
            if not UUID.fullmatch(wifi_uuid):raise ValueError('invalid-private-wifi-identity')
            self.run('nmcli','--wait','20','connection','up','uuid',wifi_uuid,'ifname','wlan0',check=False,timeout=25)
    def ready(self):
        deadline=time.monotonic()+45
        while True:
            wifi,wired=self.device('wlan0'),self.device('eth0')
            if wifi or wired:return {'wifiConnected':wifi,'wiredConnected':wired}
            if time.monotonic()>=deadline:raise ValueError('local-network-not-restored')
            time.sleep(1)
    def shutting_down(self):
        return self.run('systemctl','is-system-running',check=False).stdout.strip() in ('stopping','offline')

class Engine:
    def __init__(self,state=STATE,root=Path('/'),owner=0,ops=None,boot=None,status=STATUS):
        self.state,self.root,self.owner=state,root,owner
        self.ops=ops or Operations();self.boot=boot or Path('/proc/sys/kernel/random/boot_id').read_text().strip();self.status=status
    def report(self,phase,**values):
        self.status.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
        info=self.status.parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=self.owner or info.st_mode&0o022:raise ValueError('safe-network-status-directory-required')
        store.atomic(self.status,json.dumps({'capabilityVersion':1,'phase':phase,**values}).encode(),0o644)
    def private_json(self,path):
        data,_=store.read_file(path,self.owner,private=True)
        if len(data)>16384:raise ValueError('private-network-record-limit')
        result=json.loads(data)
        if not isinstance(result,dict):raise ValueError('private-network-record-required')
        return result
    def baseline(self):
        store.private_dir(self.state,self.owner)
        manifest=store.validate(self.state/'baseline-settings',owner=self.owner)
        metadata=self.private_json(self.state/'baseline-metadata.json')
        if metadata.get('version')!=1 or not isinstance(metadata.get('wifiUuid'),str) or not UUID.fullmatch(metadata['wifiUuid']):raise ValueError('working-baseline-metadata-required')
        found=0
        for name,value in manifest['objects'].items():
            if name.startswith('etc/NetworkManager/system-connections/') and value['kind']=='file':
                parser=configparser.ConfigParser(interpolation=None,strict=True)
                parser.read_string(store.read_file(self.state/'baseline-settings'/value['blob'],self.owner,private=True)[0].decode())
                if parser.get('connection','uuid',fallback='')==metadata['wifiUuid']:
                    found+=1
                    section='wifi-security' if parser.has_section('wifi-security') else ('802-11-wireless-security' if parser.has_section('802-11-wireless-security') else None)
                    if section is not None:
                        if parser.get(section,'key-mgmt',fallback='') not in ('wpa-psk','sae') or not parser.get(section,'psk',fallback='') or parser.get(section,'psk-flags',fallback='0')!='0':raise ValueError('persistent-owner-wifi-credential-required')
        if found!=1:raise ValueError('one-persistent-working-wifi-required-in-baseline')
        return metadata
    def capture(self):
        store.private_dir(self.state,self.owner)
        if (self.state/'baseline-metadata.json').exists():raise ValueError('baseline-replacement-refused')
        if not self.ops.device('wlan0'):raise ValueError('working-owner-wifi-required-for-baseline')
        wifi=self.ops.wifi_uuid()
        store.capture(self.state/'baseline-settings',root=self.root,owner=self.owner,baseline=True)
        store.atomic(self.state/'baseline-metadata.json',json.dumps({'version':1,'wifiUuid':wifi,'createdAt':int(time.time())}).encode())
        self.baseline();self.report('ready',ready=True,baselineVerified=True)
    def journal(self):
        value=self.private_json(self.state/'transaction.json')
        name=value.get('checkpoint')
        if value.get('version')!=1 or not isinstance(name,str) or not re.fullmatch(r'attempt-[0-9a-f]{32}',name) or value.get('phase') not in ('prepared','applied','committed','rolled-back'):raise ValueError('network-recovery-journal-invalid')
        return value
    def save_journal(self,value):store.atomic(self.state/'transaction.json',json.dumps(value).encode())
    def recover(self,*,boot_only=False,restart=False):
        path=self.state/'transaction.json'
        if not path.exists():
            try:self.baseline()
            except (OSError,ValueError):
                if not boot_only:raise
                self.report('unavailable',ready=False,baselineVerified=False);return False
            self.report('ready',ready=True,baselineVerified=True);return False
        journal=self.journal()
        if journal['phase'] in ('committed','rolled-back'):
            self.baseline()
            if not self.status.exists():self.report('ready',ready=True,baselineVerified=True,lastResetSucceeded=journal['phase']=='committed')
            return False
        if boot_only and journal.get('bootId')==self.boot:return False
        checkpoint=self.state/journal['checkpoint'];store.private_dir(checkpoint,self.owner)
        shutting_down=restart and self.ops.shutting_down()
        if restart and not shutting_down:self.ops.stop()
        store.restore(checkpoint/'settings',root=self.root,owner=self.owner)
        if shutting_down:
            # A stopping manager may rewrite its state. Keep the durable journal
            # pending so the boot guard restores again before managers start.
            self.report('rollback-deferred-to-boot',ready=True,previousSettingsRetained=True)
            return True
        journal['phase']='rolled-back';self.save_journal(journal)
        if restart:
            try:self.ops.start()
            except BaseException:
                self.report('rollback-needs-attention',ready=True,previousSettingsRestored=True,runtimeRecovered=False)
                raise
        self.report('rolled-back',ready=True,previousSettingsRestored=True)
        return True
    def reset(self):
        metadata=self.baseline()
        transaction=self.state/'transaction.json'
        if transaction.exists() and self.journal()['phase'] not in ('committed','rolled-back'):raise ValueError('unfinished-network-recovery-must-rollback-first')
        if len(list(self.state.glob('attempt-*')))>=16:raise ValueError('private-rollback-retention-limit-maintenance-required')
        name='attempt-'+uuid.uuid4().hex;checkpoint=self.state/name;checkpoint.mkdir(mode=0o700)
        store.capture(checkpoint/'settings',root=self.root,owner=self.owner)
        journal={'version':1,'checkpoint':name,'bootId':self.boot,'phase':'prepared'}
        self.save_journal(journal);self.report('restoring',ready=True,busy=True)
        try:
            self.ops.stop()
            store.restore(self.state/'baseline-settings',root=self.root,owner=self.owner)
            journal['phase']='applied';self.save_journal(journal)
            self.ops.start(metadata['wifiUuid'])
            result=self.ops.ready()
            journal['phase']='committed';self.save_journal(journal)
            self.report('complete',ready=True,restored=True,previousSettingsRetained=True,**result)
        except BaseException:
            self.recover(restart=True)
            raise

def main():
    if os.geteuid()!=0:raise PermissionError('trusted-root-service-required')
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['capture-baseline','reset','recover-boot','recover-stop','check']);args=parser.parse_args()
    store.private_dir(STATE,0)
    fd=os.open(STATE/'lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as lock:
        i=os.fstat(lock.fileno())
        if not stat.S_ISREG(i.st_mode) or i.st_uid!=0 or i.st_nlink!=1 or stat.S_IMODE(i.st_mode)!=0o600:raise ValueError('private-network-lock-required')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        engine=Engine()
        if args.action=='capture-baseline':engine.capture()
        elif args.action=='reset':
            if store.read_file(STATE/'installed',0,private=True)[0]!=b'local-network-recovery-v1\n':raise ValueError('completed-installation-required')
            engine.reset()
        elif args.action=='recover-boot':engine.recover(boot_only=True)
        elif args.action=='recover-stop':engine.recover(restart=True)
        else:engine.baseline();engine.report('ready',ready=True,baselineVerified=True)
    print('PASS: fixed private network recovery operation completed')
if __name__=='__main__':
    try:main()
    except BaseException as error:
        print('STOP: network recovery needs review ('+type(error).__name__+')',file=sys.stderr)
        raise SystemExit(1) from None
