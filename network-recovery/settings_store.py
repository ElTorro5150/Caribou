"""Bounded private network snapshots. Never follows configuration symlinks."""
import hashlib,json,os,re,stat,tempfile
from pathlib import Path,PurePosixPath

TREES=('etc/NetworkManager/conf.d','etc/NetworkManager/system-connections',
       'etc/network/interfaces.d','run/NetworkManager/system-connections',
       'run/NetworkManager/conf.d','run/NetworkManager/devices')
FILES=('etc/NetworkManager/NetworkManager.conf','etc/network/interfaces','etc/resolv.conf',
       'var/lib/NetworkManager/NetworkManager.state','var/lib/NetworkManager/NetworkManager-intern.conf',
       'var/lib/NetworkManager/no-auto-default.state')
RESOLVERS={'/run/NetworkManager/resolv.conf','/var/run/NetworkManager/resolv.conf',
           '/run/systemd/resolve/stub-resolv.conf','/run/systemd/resolve/resolv.conf','/run/resolvconf/resolv.conf'}
MAX_FILES=256
MAX_BYTES=4*1024*1024

def sha(data):return hashlib.sha256(data).hexdigest()
def name_ok(name):
    return isinstance(name,str) and name not in ('.','..') and 0<len(name.encode())<=255 and '/' not in name and not any(ord(c)<32 or ord(c)==127 for c in name)
def allowed(path):
    if path in FILES:return True
    p=PurePosixPath(path)
    return str(p.parent) in TREES and name_ok(p.name)
def private_dir(path,owner):
    i=path.lstat()
    if not stat.S_ISDIR(i.st_mode) or i.st_uid!=owner or stat.S_IMODE(i.st_mode)!=0o700:raise ValueError('private-network-snapshot-directory-required')
def safe_parents(path,root,owner):
    for p in (path,*path.parents):
        if p==root.parent and p!=root:break
        i=p.lstat()
        if not stat.S_ISDIR(i.st_mode) or i.st_uid!=owner or i.st_mode&0o022:raise ValueError('unsafe-network-configuration-parent')
        if p==root:break
def read_file(path,owner,*,private=False):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        before=os.fstat(f.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_uid!=owner or before.st_nlink!=1 or before.st_mode&0o022 or before.st_size>MAX_BYTES:raise ValueError('unsafe-network-file')
        if private and stat.S_IMODE(before.st_mode)!=0o600:raise ValueError('private-snapshot-file-required')
        data=f.read(MAX_BYTES+1);after=os.fstat(f.fileno())
        if len(data)!=before.st_size or (before.st_mtime_ns,before.st_ctime_ns)!=(after.st_mtime_ns,after.st_ctime_ns):raise ValueError('network-file-changed-during-capture')
    return data,before
def atomic(path,data,mode=0o600,gid=None):
    fd,temp=tempfile.mkstemp(prefix='.steve-network-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as out:
            out.write(data);out.flush();os.fchmod(out.fileno(),mode)
            if gid is not None:os.fchown(out.fileno(),-1,gid)
            os.fsync(out.fileno())
        os.replace(temp,path)
        directory=os.open(path.parent,os.O_RDONLY)
        try:os.fsync(directory)
        finally:os.close(directory)
    finally:Path(temp).unlink(missing_ok=True)
def collect(root,owner):
    names=set();dirs={}
    for relative in TREES:
        p=root/relative
        if p.exists() or p.is_symlink():
            safe_parents(p,root,owner)
            children=list(p.iterdir())
            if len(children)>MAX_FILES:raise ValueError('too-many-network-files')
            for child in children:
                if not name_ok(child.name):raise ValueError('unsupported-network-file-name')
                names.add(relative+'/'+child.name)
            dirs[relative]=True
        else:dirs[relative]=False
    for relative in FILES:
        p=root/relative
        if p.exists() or p.is_symlink():names.add(relative)
    if len(names)>MAX_FILES:raise ValueError('too-many-network-files')
    return sorted(names),dirs
def capture(destination,*,root=Path('/'),owner=0,baseline=False):
    private_dir(destination.parent,owner)
    if destination.exists() or destination.is_symlink():raise ValueError('existing-network-snapshot-refused')
    names,dirs=collect(root,owner);destination.mkdir(mode=0o700)
    manifest={'version':1,'objects':{},'directories':dirs};total=0
    for index,relative in enumerate(names):
        path=root/relative;safe_parents(path.parent,root,owner);i=path.lstat()
        if stat.S_ISLNK(i.st_mode):
            target=os.readlink(path)
            if relative!='etc/resolv.conf' or i.st_uid!=owner or len(target)>255 or (baseline and target not in RESOLVERS):raise ValueError('unsupported-network-config-symlink')
            manifest['objects'][relative]={'kind':'symlink','target':target}
        else:
            data,i=read_file(path,owner)
            if baseline and relative.startswith('etc/NetworkManager/system-connections/') and relative.endswith('.nmconnection') and stat.S_IMODE(i.st_mode)!=0o600:raise ValueError('private-wifi-profile-required')
            total+=len(data)
            if total>MAX_BYTES:raise ValueError('network-snapshot-size-limit')
            blob=f'{index:04d}.bin';atomic(destination/blob,data)
            manifest['objects'][relative]={'kind':'file','blob':blob,'bytes':len(data),'sha256':sha(data),'mode':stat.S_IMODE(i.st_mode),'gid':i.st_gid}
    if collect(root,owner)!=(names,dirs):raise ValueError('network-file-inventory-changed')
    for relative,value in manifest['objects'].items():
        p=root/relative
        if value['kind']=='file' and sha(read_file(p,owner)[0])!=value['sha256']:raise ValueError('network-file-changed-after-capture')
        if value['kind']=='symlink' and os.readlink(p)!=value['target']:raise ValueError('resolver-link-changed-after-capture')
    atomic(destination/'manifest.json',json.dumps(manifest,sort_keys=True).encode())
    validate(destination,owner=owner)
    return manifest
def validate(source,*,owner=0):
    private_dir(source,owner)
    raw,_=read_file(source/'manifest.json',owner,private=True)
    if len(raw)>128*1024:raise ValueError('network-manifest-size-limit')
    manifest=json.loads(raw)
    if manifest.get('version')!=1 or set(manifest.get('directories',{}))!=set(TREES):raise ValueError('network-snapshot-schema')
    if any(type(v) is not bool for v in manifest['directories'].values()):raise ValueError('network-directory-schema')
    objects=manifest.get('objects');expected={'manifest.json'};total=0
    if not isinstance(objects,dict) or len(objects)>MAX_FILES:raise ValueError('network-snapshot-schema')
    for relative,value in objects.items():
        if not allowed(relative) or not isinstance(value,dict):raise ValueError('network-snapshot-path-refused')
        if value.get('kind')=='symlink':
            if relative!='etc/resolv.conf' or not isinstance(value.get('target'),str) or len(value['target'])>255 or '\0' in value['target']:raise ValueError('network-link-refused')
        elif value.get('kind')=='file':
            blob=value.get('blob','')
            if not re.fullmatch(r'[0-9]{4}\.bin',blob) or blob in expected:raise ValueError('network-blob-refused')
            expected.add(blob);data,_=read_file(source/blob,owner,private=True);total+=len(data)
            if total>MAX_BYTES or len(data)!=value.get('bytes') or sha(data)!=value.get('sha256'):raise ValueError('network-snapshot-integrity')
            if type(value.get('mode')) is not int or value['mode']&~0o777 or value['mode']&0o022 or type(value.get('gid')) is not int or not 0<=value['gid']<=65535:raise ValueError('network-snapshot-metadata')
        else:raise ValueError('network-snapshot-object-refused')
    if set(p.name for p in source.iterdir())!=expected:raise ValueError('extra-network-snapshot-files')
    return manifest
def restore(source,*,root=Path('/'),owner=0):
    manifest=validate(source,owner=owner)
    current,_=collect(root,owner)
    for relative in current:safe_parents((root/relative).parent,root,owner)
    for relative in ('etc/NetworkManager','etc/network','var/lib/NetworkManager','run/NetworkManager'):
        p=root/relative
        required=any(name.startswith(relative+'/') for name in manifest['objects']) or any(present and name.startswith(relative+'/') for name,present in manifest['directories'].items())
        if required and not p.exists():
            safe_parents(p.parent,root,owner);p.mkdir(mode=0o700 if relative=='var/lib/NetworkManager' else 0o755)
    for relative in TREES:
        p=root/relative
        if manifest['directories'][relative] and not p.exists():
            safe_parents(p.parent,root,owner);p.mkdir(mode=0o700 if relative.endswith('system-connections') else 0o755)
    # Check all destination parents before replacing or removing anything.
    for relative in manifest['objects']:safe_parents((root/relative).parent,root,owner)
    for relative,value in manifest['objects'].items():
        p=root/relative
        if value['kind']=='file':atomic(p,read_file(source/value['blob'],owner,private=True)[0],value['mode'],value['gid'])
        else:
            temporary=p.parent/'.steve-network-resolver-new'
            if temporary.exists() or temporary.is_symlink():raise ValueError('existing-network-link-staging-refused')
            try:os.symlink(value['target'],temporary);os.replace(temporary,p)
            finally:temporary.unlink(missing_ok=True)
    for relative in set(current)-set(manifest['objects']):
        p=root/relative
        if p.is_dir() and not p.is_symlink():raise ValueError('unexpected-network-directory-retained')
        p.unlink()
    # Make removals and resolver-link renames durable before the caller marks
    # the transaction committed; atomic file writes already sync their parents.
    for directory in {(root/name).parent for name in set(current)|set(manifest['objects'])}:
        fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
    actual,_=collect(root,owner)
    if set(actual)!=set(manifest['objects']):raise ValueError('restored-network-inventory-mismatch')
    for relative,value in manifest['objects'].items():
        p=root/relative
        if value['kind']=='symlink':
            if not p.is_symlink() or os.readlink(p)!=value['target']:raise ValueError('restored-network-link-mismatch')
        else:
            data,info=read_file(p,owner)
            if sha(data)!=value['sha256'] or stat.S_IMODE(info.st_mode)!=value['mode'] or info.st_gid!=value['gid']:raise ValueError('restored-network-readback-mismatch')
    return len(manifest['objects'])
