"""Fetch and verify the pinned public SonicPad Bookworm base; no private captures."""
import argparse,hashlib,json,os,re,urllib.request,zipfile
from pathlib import Path
BASE='https://github.com/Teichoui/SonicPad-Debian/releases/download/v1.0-bookworm/'
NAME='debian_r818_sonic_lcd_uart0'
ZIP_BYTES=1097664165

def fetch(directory):
 directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
 def status(state,**fields):
  p=directory/'upstream-status.json';temp=p.with_suffix('.tmp')
  temp.write_text(json.dumps({'state':state,**fields},sort_keys=True));os.replace(temp,p)
 request=urllib.request.Request(BASE+NAME+'.img.sha256',headers={'User-Agent':'Steve-Release-Builder'})
 with urllib.request.urlopen(request,timeout=30) as response:checksum=response.read(4096).decode('ascii')
 match=re.fullmatch(r'([a-fA-F0-9]{64})\s+\*?'+re.escape(NAME)+r'\.img\s*',checksum)
 if not match:raise ValueError('invalid_upstream_checksum_record')
 expected=match[1].lower()
 image=directory/(NAME+'.img')
 if image.exists():
  with image.open('rb') as source:actual=hashlib.file_digest(source,'sha256').hexdigest()
  if actual!=expected:raise ValueError('existing_image_mismatch')
  status('verified-upstream-base',imageBytes=image.stat().st_size,source=BASE)
  print('PASS: existing official base image matches published checksum',flush=True);return
 zip_path=directory/(NAME+'.zip');part=zip_path.with_suffix('.zip.part')
 if not zip_path.exists():
  offset=part.stat().st_size if part.exists() else 0
  if offset>ZIP_BYTES:raise ValueError('oversized_partial_download')
  if offset<ZIP_BYTES:
   headers={'User-Agent':'Steve-Release-Builder'}
   if offset:headers['Range']='bytes='+str(offset)+'-'
   request=urllib.request.Request(BASE+NAME+'.zip',headers=headers)
   with urllib.request.urlopen(request,timeout=60) as response:
    if offset and response.status==206:
     if not response.headers.get('Content-Range','').startswith('bytes '+str(offset)+'-'):raise ValueError('resume_range_mismatch')
     mode='ab'
    else:offset=0;mode='wb'
    report=offset
    with part.open(mode) as target:
     while True:
      data=response.read(1024*1024)
      if not data:break
      target.write(data);offset+=len(data)
      if offset>ZIP_BYTES:raise ValueError('download_size_exceeded')
      if offset-report>=64*1024*1024:
       target.flush();status('downloading-public-base',downloadedBytes=offset,totalBytes=ZIP_BYTES)
       print('Public base download MiB:',offset//1048576,flush=True);report=offset
     target.flush();os.fsync(target.fileno())
  if part.stat().st_size!=ZIP_BYTES:raise ValueError('download_truncated')
  os.replace(part,zip_path)
 if zip_path.stat().st_size!=ZIP_BYTES:raise ValueError('existing_zip_size_mismatch')
 status('verifying-public-base',zipBytes=ZIP_BYTES)
 temporary=image.with_suffix('.img.part');digest=hashlib.sha256()
 with zipfile.ZipFile(zip_path) as archive:
  entries=[entry for entry in archive.infolist() if Path(entry.filename).name==NAME+'.img' and not entry.is_dir()]
  if len(entries)!=1 or not 0<entries[0].file_size<=16*1024**3:raise ValueError('unexpected_base_archive')
  with archive.open(entries[0]) as source,temporary.open('wb') as target:
   while True:
    data=source.read(4*1024*1024)
    if not data:break
    digest.update(data);target.write(data)
   target.flush();os.fsync(target.fileno())
 if digest.hexdigest()!=expected:raise ValueError('upstream_image_checksum_mismatch')
 os.replace(temporary,image)
 (directory/(NAME+'.img.sha256')).write_text(checksum)
 status('verified-upstream-base',imageBytes=image.stat().st_size,source=BASE)
 print('PASS: official base extracted and full published image checksum verified; no image modifications or device writes',flush=True)

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--directory',required=True);args=parser.parse_args()
 try:fetch(args.directory)
 except Exception as error:
  print('FAIL: public-base preparation; category='+type(error).__name__,flush=True)
  raise SystemExit(1)
