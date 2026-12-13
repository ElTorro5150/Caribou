"""Owner-authenticated, offline NEW package stage. Never starts a browser.

Delivery injects the reviewed signed-index package inventory and bundle pins.
No network, display, kernel, service-start or firmware operations are provided.
"""
import argparse,hashlib,io,json,os,platform,shutil,stat,subprocess,tempfile,zipfile
from pathlib import Path

PACKAGES={}
BUNDLE_SHA='f86acdaeee8a1472abe385581a9408b1e192149b459d24c36d66d92975c3ab46'
MANIFEST_SHA=''
EXPECTED_COUNT=47
INPUT=Path('/run/steve-portal-browser-dependencies-v2')
STATE=Path('/var/lib/steve-portal-browser-dependencies-v2')
STATUS=Path('/run/steve-portal-browser-dependencies-v2-status.json')
REQUIRE_PRIOR_FAILURE=False # Corrected owner retry injects True.
PRIOR_STATE=Path('/var/lib/steve-portal-browser-dependencies-v1')
PRIOR_STATUS=Path('/run/steve-portal-browser-dependencies-v1-status.json')
POLICY=Path('/usr/sbin/policy-rc.d')
PROVISIONED=Path('/run/steve-provisioned')
POLICY_BYTES=b'#!/bin/sh\nexit 101\n'
SERVICES=('frameos.service','steve5150-app.service','steve5150-caddy.service')

def sha(data):return hashlib.sha256(data).hexdigest()
def read_file(path,limit):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        info=os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o022 or info.st_size>limit:
            raise ValueError('trusted-bounded-root-file-required')
        value=f.read(limit+1)
        if len(value)!=info.st_size:raise ValueError('input-changed')
        return value
def private_directory(path):
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o700:
        raise ValueError('private-root-directory-required')
def sync_directory(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def atomic(path,data,mode=0o600):
    fd,temp=tempfile.mkstemp(prefix='.browser-package-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fchmod(f.fileno(),mode);os.fsync(f.fileno())
        os.replace(temp,path);sync_directory(path.parent)
    finally:Path(temp).unlink(missing_ok=True)
def report(state,**values):atomic(STATUS,(json.dumps({'state':state,**values})+'\n').encode(),0o644)
def journal(value):atomic(STATE/'journal.json',(json.dumps(value)+'\n').encode())
def run(args,*,timeout=60,allow_missing=False):
    env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C','DEBIAN_FRONTEND':'noninteractive','APT_CONFIG':str(INPUT/'apt.conf')}
    result=subprocess.run(args,capture_output=True,text=True,timeout=timeout,env=env)
    if result.returncode and not (allow_missing and result.returncode==1):
        if STATE.exists():atomic(STATE/'last-operation.log',(result.stdout+result.stderr).encode())
        raise ValueError('fixed-package-operation-failed')
    return result

def unpack(data,destination):
    if len(PACKAGES)!=EXPECTED_COUNT or sha(data)!=BUNDLE_SHA:raise ValueError('exact-signed-package-bundle-required')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries=archive.infolist();names=[entry.filename for entry in entries]
        expected={'signed-package-receipt.json'}|{item['file'] for item in PACKAGES.values()}
        if len(entries)!=EXPECTED_COUNT+1 or set(names)!=expected or len(set(names))!=len(names):raise ValueError('unexpected-package-bundle-entry')
        if any(entry.is_dir() or entry.file_size>128*1024**2 or (entry.external_attr>>16)&0o170000==0o120000 for entry in entries):raise ValueError('package-bundle-link-or-size-refused')
        manifest=archive.read('signed-package-receipt.json')
        if len(manifest)>65536 or sha(manifest)!=MANIFEST_SHA:raise ValueError('signed-package-receipt-pin-mismatch')
        record=json.loads(manifest)
        if record.get('packages')!=PACKAGES or record.get('signedIndexHashesVerified') is not True or record.get('newPackagesOnly') is not True:
            raise ValueError('signed-package-inventory-differs')
        values={}
        for name,item in PACKAGES.items():
            filename=item['file']
            if Path(filename).name!=filename or '/' in filename or '\\' in filename or not filename.endswith('.deb'):
                raise ValueError('fixed-package-filename-required')
            info=archive.getinfo(filename)
            if info.file_size!=item['bytes'] or item['architecture'] not in ('arm64','all'):raise ValueError('package-size-or-architecture-refused')
            value=archive.read(filename)
            if sha(value)!=item['sha256']:raise ValueError('package-content-pin-mismatch')
            values[filename]=value
    destination.mkdir(mode=0o700)
    for filename,value in values.items():
        with (destination/filename).open('xb') as f:f.write(value);f.flush();os.fchmod(f.fileno(),0o600);os.fsync(f.fileno())
    sync_directory(destination)

def missing_packages():
    missing=[]
    for name,item in sorted(PACKAGES.items()):
        result=run(['/usr/bin/dpkg-query','-W','-f=${db:Status-Status} ${Version}',name],allow_missing=True)
        fields=result.stdout.strip().split()
        if result.returncode==1 and not fields:missing.append(name)
        elif fields==['installed',item['version']]:pass
        elif fields==['not-installed']:missing.append(name)
        else:raise ValueError('existing-package-version-or-state-refused')
    return missing

def check_plan(text,missing):
    installed={};configured={}
    for raw in text.splitlines():
        parts=raw.split()
        if not parts:continue
        if parts[0]=='Remv':raise ValueError('package-removal-refused')
        if parts[0] in ('Inst','Conf'):
            if len(parts)<3 or not parts[2].startswith('('):raise ValueError('package-upgrade-or-invalid-plan-refused')
            name=parts[1].split(':')[0];version=parts[2][1:]
            target=installed if parts[0]=='Inst' else configured
            if name not in missing or name in target or version!=PACKAGES[name]['version']:raise ValueError('unreviewed-package-change-refused')
            target[name]=version
    if set(installed)!=set(missing) or set(configured)!=set(missing):raise ValueError('unreviewed-package-configuration-refused')

def require_known_prior_failure():
    """A retry admits only the observed no-download cache failure, no blind resume."""
    private_directory(PRIOR_STATE)
    previous=json.loads(read_file(PRIOR_STATUS,8192))
    if previous!={'state':'incomplete-browser-package-stage-needs-review','browserStarted':False,'automaticDaemonPolicyRetained':False}:
        raise ValueError('previous-stage-needs-separate-review')
    record=json.loads(read_file(PRIOR_STATE/'journal.json',8192))
    if record.get('phase')!='installing-new-packages':raise ValueError('previous-stage-phase-refused')
    text=read_file(PRIOR_STATE/'last-operation.log',2*1024**2).decode('utf-8',errors='replace')
    errors=[line for line in text.splitlines() if line.startswith('E:')]
    prefix="E: Internal Error, Pathname to install is not absolute '"
    filenames={item['file'] for item in PACKAGES.values()}
    if not errors or len(errors)>len(PACKAGES) or any(not line.startswith(prefix) or not line.endswith("'") or line[len(prefix):-1] not in filenames for line in errors):
        raise ValueError('previous-package-failure-is-not-the-reviewed-cache-error')
    # If anything was installed or changed since the failed attempt, its old
    # exact NEW/Conf plan will no longer match. Preserve everything and refuse.
    check_plan(read_file(PRIOR_STATE/'new-package-plan.log',65536).decode(),missing_packages())

def suppress_daemons():
    # Never overwrite an owner-provided policy, even temporarily.
    fd=os.open(POLICY,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o700)
    with os.fdopen(fd,'wb') as f:
        f.write(POLICY_BYTES);f.flush();os.fchmod(f.fileno(),0o700);os.fsync(f.fileno());info=os.fstat(f.fileno())
    sync_directory(POLICY.parent)
    journal({'phase':'installing-new-packages','policyDevice':info.st_dev,'policyInode':info.st_ino})

def remove_own_policy(record):
    if not POLICY.exists() and not POLICY.is_symlink():return
    info=POLICY.lstat()
    if info.st_dev!=record.get('policyDevice') or info.st_ino!=record.get('policyInode') or sha(read_file(POLICY,4096))!=sha(POLICY_BYTES):
        raise ValueError('changed-or-unowned-daemon-policy-retained')
    POLICY.unlink();sync_directory(POLICY.parent)

def cleanup():
    if not STATE.exists():return
    private_directory(STATE)
    path=STATE/'journal.json'
    if not path.exists():
        report('incomplete-browser-package-stage-needs-review',browserStarted=False);return
    record=json.loads(read_file(path,8192))
    if record.get('phase')=='complete':return
    try:remove_own_policy(record)
    except ValueError:
        report('incomplete-browser-package-stage-policy-needs-review',browserStarted=False,automaticDaemonPolicyRetained=True)
        raise
    report('incomplete-browser-package-stage-needs-review',browserStarted=False,automaticDaemonPolicyRetained=False)

def install():
    if platform.release()!='4.9.191-steve-portal-candidate' or run(['/usr/bin/dpkg','--print-architecture']).stdout.strip()!='arm64':
        raise ValueError('accepted-arm-kernel-required')
    if not PROVISIONED.is_file():raise ValueError('provisioned-appliance-required')
    private_directory(INPUT)
    for path in (STATE,POLICY):
        if path.exists() or path.is_symlink():raise ValueError('existing-install-state-or-policy-refused')
    if REQUIRE_PRIOR_FAILURE:require_known_prior_failure()
    if shutil.disk_usage(STATE.parent).free<1024**3:raise ValueError('package-space-reserve-required')
    if run(['/usr/bin/dpkg','--audit']).stdout.strip():raise ValueError('existing-dpkg-repair-required')
    for service in SERVICES:
        if run(['/usr/bin/systemctl','is-active',service]).stdout.strip()!='active':raise ValueError('working-display-and-ssmp-required')
    data=read_file(INPUT/'packages.zip',128*1024**2)
    if sha(data)!=BUNDLE_SHA or len(PACKAGES)!=EXPECTED_COUNT:raise ValueError('exact-signed-package-input-required')
    STATE.mkdir(mode=0o700);STATE.chmod(0o700);sync_directory(STATE.parent)
    try:
        unpack(data,STATE/'packages')
        for name,item in PACKAGES.items():
            output=run(['/usr/bin/dpkg-deb','-f',str(STATE/'packages'/item['file']),'Package','Version','Architecture']).stdout.splitlines()
            expected=['Package: '+name,'Version: '+item['version'],'Architecture: '+item['architecture']]
            if output!=expected:raise ValueError('package-control-metadata-differs')
        missing=missing_packages()
        if missing:
            (INPUT/'apt.conf.d').mkdir(mode=0o700);(INPUT/'lists').mkdir(mode=0o700);(INPUT/'lists/partial').mkdir(mode=0o700)
            (STATE/'packages/partial').mkdir(mode=0o700)
            atomic(INPUT/'empty.conf',b'');atomic(INPUT/'empty.list',b'')
            # --no-download also prevents APT's local-file acquisition. The
            # verified .debs must already be its archives, not merely filenames
            # passed to install. Keep the cache private; never weaken offline mode.
            config=(f'Dir::Etc::parts "{INPUT}/apt.conf.d";\nDir::Etc::main "{INPUT}/empty.conf";\nDir::Etc::sourcelist "{INPUT}/empty.list";\nDir::Etc::sourceparts "-";\nDir::State::lists "{INPUT}/lists";\nDir::Cache::archives "{STATE}/packages";\nAPT::Get::AllowUnauthenticated "false";\n').encode()
            atomic(INPUT/'apt.conf',config)
            arguments=[str(STATE/'packages'/PACKAGES[name]['file']) for name in missing]
            options=['--no-download','--no-install-recommends','--no-upgrade','--no-remove','-o','DPkg::Options::=--force-confold']
            plan=run(['/usr/bin/apt-get','-s',*options,'install',*arguments],timeout=180).stdout
            check_plan(plan,missing);atomic(STATE/'new-package-plan.log',plan.encode())
            suppress_daemons()
            run(['/usr/bin/apt-get','-y',*options,'install',*arguments],timeout=1500)
            record=json.loads(read_file(STATE/'journal.json',8192));remove_own_policy(record)
        if missing_packages():raise ValueError('new-package-install-readback-failed')
        if run(['/usr/bin/dpkg','--audit']).stdout.strip():raise ValueError('new-package-stage-needs-review')
        for service in SERVICES:
            if run(['/usr/bin/systemctl','is-active',service]).stdout.strip()!='active':raise ValueError('appliance-service-needs-review')
        journal({'phase':'complete'})
        report('complete-signed-browser-dependencies-installed-no-browser-started',newPackagesOnly=True,
               signedInputHashesVerified=True,packageVersionsVerified=True,browserStarted=False,
               displayServicesRestarted=False,rebootPerformed=False)
    except BaseException:
        cleanup();raise
    print('PASS: signed browser dependencies ready; browser not started; slideshow and SSMP running')

def main():
    if os.geteuid()!=0:raise PermissionError('owner-root-authentication-required')
    os.umask(0o077)
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['install','cleanup']);arguments=parser.parse_args()
    if arguments.action=='install':install()
    else:cleanup()

if __name__=='__main__':
    try:main()
    except BaseException:
        print('STOP: browser dependency stage needs private review',flush=True)
        raise SystemExit(1) from None
