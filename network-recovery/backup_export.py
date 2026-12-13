"""Separate PRIVATE baseline export, never mixed into the public-code helper tar."""
import io,json,os,stat,tarfile,tempfile
from pathlib import Path
import settings_store as store
from reset_control import Engine

def export(state,destination,uid,gid,*,owner=0):
    Engine(state=state,owner=owner).baseline()
    source=state/'baseline-settings';manifest=store.validate(source,owner=owner)
    names=['manifest.json']+[value['blob'] for value in manifest['objects'].values() if value['kind']=='file']
    payload={'network-baseline/settings/'+name:store.read_file(source/name,owner,private=True)[0] for name in names}
    payload['network-baseline/metadata.json']=store.read_file(state/'baseline-metadata.json',owner,private=True)[0]
    directory=destination.parent.lstat()
    if not stat.S_ISDIR(directory.st_mode) or directory.st_uid!=owner or directory.st_mode&0o027:raise ValueError('private-backup-cache-required')
    if destination.is_symlink():raise ValueError('linked-private-export-refused')
    fd,temporary=tempfile.mkstemp(prefix='.network-baseline-',dir=destination.parent)
    try:
        with os.fdopen(fd,'w+b') as output:
            with tarfile.open(fileobj=output,mode='w') as archive:
                for name,data in payload.items():
                    entry=tarfile.TarInfo(name);entry.size=len(data);entry.mode=0o600
                    archive.addfile(entry,io.BytesIO(data))
            output.flush();os.fchmod(output.fileno(),0o600);os.fchown(output.fileno(),uid,gid);os.fsync(output.fileno())
            # Keep using the already-open descriptor after chown. The hardened
            # helper has CAP_CHOWN but deliberately no DAC override capability.
            output.seek(0)
            with tarfile.open(fileobj=output,mode='r:') as archive:
                if set(archive.getnames())!=set(payload):raise ValueError('private-baseline-export-inventory')
                for entry in archive.getmembers():
                    if not entry.isfile() or entry.mode!=0o600 or archive.extractfile(entry).read()!=payload[entry.name]:raise ValueError('private-baseline-export-readback')
        os.replace(temporary,destination)
    finally:Path(temporary).unlink(missing_ok=True)
    return {'privateBaselineExportVerified':True,'privateFiles':len(payload)}
