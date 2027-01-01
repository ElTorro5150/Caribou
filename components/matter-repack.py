"""Recreate the R5B Matter module archive from the pinned earlier archive. Python 3.11+."""
import sys,hashlib,tarfile,io,gzip
from pathlib import Path
def h(blob):return hashlib.sha256(blob).hexdigest()
def need(ok):
 if not ok:raise ValueError('Unexpected input or output, archive refused')
def repack(source,folder):
 need(h(source)=='eca5a46dc9d5e70e886a44a717719ac9bb71d236800c9dc9fcf2e3bdd80b15b8')
 changes={'node_modules/@matter/nodejs/'+kind+'/storage/sqlite/platform/NodeJsSqlite.'+ext for kind,ext in [('src','ts'),('dist/esm','js'),('dist/cjs','js')]}
 seen=set()
 buf=io.BytesIO()
 with tarfile.open(fileobj=io.BytesIO(source),mode='r|gz') as old,gzip.GzipFile(fileobj=buf,mode='wb',filename='',mtime=0,compresslevel=6) as gz,tarfile.open(fileobj=gz,mode='w|',format=tarfile.PAX_FORMAT) as new:
  for entry in old:
   n=entry.name
   need(n.startswith('node_modules/') and '\\' not in n and '..' not in n.split('/') and n not in seen and entry.isfile() and not entry.sparse)
   seen.add(n)
   content=(folder/n[len('node_modules/'):]).read_bytes() if n in changes else old.extractfile(entry).read()
   member=tarfile.TarInfo(n)
   member.mode=entry.mode&0o777
   member.size=len(content)
   new.addfile(member,io.BytesIO(content))
 need(changes<=seen and len(seen)==27812)
 data=buf.getvalue()
 need(h(data)=='f0e86f640b6500a75a747bf96d76c9556da7b3970480dde12f9ae38fac9a9127')
 return data
if __name__=='__main__':
 if len(sys.argv)!=3:raise SystemExit('Usage: matter-repack.py earlier-modules.tgz new-modules.tgz')
 data=repack(Path(sys.argv[1]).read_bytes(),Path(__file__).resolve().parents[1]/'matter-changes')
 with Path(sys.argv[2]).open('xb') as target:target.write(data)
 print(h(data))
