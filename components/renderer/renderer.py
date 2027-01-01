"""Check an authenticated Caribou source ZIP. Optionally export the renderer source set."""
from pathlib import Path
import argparse, csv, hashlib, io, json, re, tarfile, zipfile, subprocess
SOURCE='d575b688f8263e3699899400785142c199a7009d7098bcf75fbe5747b88351fe'
HOME='components/renderer/'
def sha(b):
    return hashlib.sha256(b).hexdigest()
def check(ok):
    if not ok:
        raise ValueError("Unrecognized source or digest mismatch")
def check_zip(source,upstream):
    with zipfile.ZipFile(source) as z:
        names=z.namelist()
        check(len(names)==len(set(n.casefold() for n in names)) and len(names)<5000)
        check(sum(i.file_size for i in z.infolist())<190*1024**2)
        raw=z.read(HOME+'sources.json')
        check(sha(raw)==SOURCE)
        items=json.loads(raw)
        mapping=csv.DictReader(io.StringIO(z.read(HOME+'inputs.tsv').decode('utf-8')),delimiter='\t')
        files={}
        for row in mapping:
            p=row['path']
            check(p not in files and p in items and re.fullmatch(r'(sources/frameos|home/\.nimble/pkgs2)/[a-zA-Z0-9._+/-]+',p))
            check(not set(p.split('/')).intersection({'','.','..'}))
            if row['archive']=='@frameos':
                test=p.removeprefix('sources/')
                check(test in ('frameos/src/frameos/server/tests/test_tls_listener.nim',
                               'frameos/src/frameos/server/tests/test_settings_apply_routes.nim'))
                if upstream is None:
                    raise ValueError('Provide --frameos pointing at the pinned FrameOS source tree for two test fixtures')
                b=subprocess.check_output(['git','-C',str(upstream),'--no-replace-objects',
                                           'cat-file','blob','c4aa43beae820167b46eda60ea605ce26f61af05:'+test])
            else:
                b=z.read(row['archive'])
            check(sha(b)==row['sha256']==items[p])
            files[p]=b
        check(len(files)==len(items)==866)
        return files
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source',type=Path)
    ap.add_argument('--tar',type=Path,help='Write a new uncompressed source tar file')
    ap.add_argument('--frameos',type=Path,required=True,help='Trusted FrameOS Git repo containing the pinned base')
    opt=ap.parse_args()
    files=check_zip(opt.source,opt.frameos)
    if opt.tar:
        with tarfile.open(opt.tar,'x:',format=tarfile.PAX_FORMAT) as tar:
            for path,data in sorted(files.items()):
                item=tarfile.TarInfo(path)
                item.size=len(data)
                item.mode=0o644
                tar.addfile(item,io.BytesIO(data))
    print('Verified',len(files),'renderer source files')
if __name__=='__main__':
    main()

