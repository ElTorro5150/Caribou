"""Build an UNTESTED PhoenixSuit candidate from public base + clean audited root.

Offline streams only: no devices, private captures, uploads or firmware execution.
"""
import argparse,array,hashlib,io,json,struct,sys,zlib
from pathlib import Path
from imagewty_inventory import inventory,payload_word_sum
from imagewty_repack import repack
from recovery_sparse import encode,verify
from brand_public_resource import replacement
PUBLIC_BASE_SHA256='61452cc1145fa517a016948ed9c3ec511b04f132a94f656b648d862195a68dee'

class View:
 def __init__(self,stream,offset,size):self.stream=stream;self.offset=offset;self.size=size;self.position=0
 def seek(self,position,whence=0):
  if whence==1:position+=self.position
  elif whence==2:position+=self.size
  if not 0<=position<=self.size:raise ValueError('view-out-of-bounds')
  self.position=position;return position
 def tell(self):return self.position
 def read(self,count=-1):
  if count<0:count=self.size-self.position
  count=min(count,self.size-self.position);self.stream.seek(self.offset+self.position)
  data=self.stream.read(count);self.position+=len(data);return data

def sha(stream,size):
 result=hashlib.sha256()
 while size:
  data=stream.read(min(size,8*1024**2))
  if not data:raise ValueError('truncated-stream')
  result.update(data);size-=len(data)
 return result.hexdigest()

def root_partition_capacity(data):
 if data[512:520]!=b'EFI PART':raise ValueError('unexpected-public-gpt')
 size,expected=struct.unpack_from('<II',data,512+12);header=bytearray(data[512:512+size])
 if not 92<=size<=512:raise ValueError('unexpected-public-gpt-header')
 struct.pack_into('<I',header,16,0)
 if zlib.crc32(header)!=expected:raise ValueError('public-gpt-header-checksum')
 lba,count,stride,crc=struct.unpack_from('<QIII',data,512+72)
 if not 1<=count<=128 or stride!=128:raise ValueError('unsupported-public-gpt-entries')
 entries=data[lba*512:lba*512+count*stride]
 if len(entries)!=count*stride or zlib.crc32(entries)!=crc:raise ValueError('public-gpt-entry-checksum')
 roots=[]
 for i in range(count):
  item=entries[i*stride:(i+1)*stride];name=item[56:128].decode('utf-16le').split('\0',1)[0]
  if name=='rootfs':
   first,last=struct.unpack_from('<QQ',item,32)
   if last<first:raise ValueError('invalid-public-root-partition')
   roots.append((last-first+1)*512)
 if len(roots)!=1:raise ValueError('ambiguous-public-root-partition')
 return roots[0]

ACCEPTED_PORTAL_BOOT_SHA256='63d704ce69b2c3757e7e5930c068d4728edecf2f6103cafcd9a8e834980c01ed'
ACCEPTED_PORTAL_BOOT_BYTES=12347392

def build(base,root,resource,report,output,boot=None):
 base,root,resource,output=map(Path,(base,root,resource,output));report=json.loads(Path(report).read_bytes())
 if not (report.get('freshPopulation') is True and report.get('ownerStateGatesPassed') is True and report.get('unexpectedPrivateKeyMaterialMatches')==0 and report.get('documentedPublicSelfTestVectorMatches')==6 and report.get('publicCryptoLibraryChecksumMatches') is True and report.get('freeBlocksVerifiedZero',0)>0):raise ValueError('completed-clean-root-audit-required')
 if root.is_symlink() or root.stat().st_size!=report['imageBytes']:raise ValueError('audited-root-size')
 if output.exists() or output.is_symlink():raise ValueError('existing-container-refused')
 sparse_path=output.with_suffix('.root.sparse')
 with root.open('rb') as source,sparse_path.open('x+b') as sparse:
  encoded=encode(source,root.stat().st_size,sparse)
  if encoded['sha256']!=report['sha256']:raise ValueError('audited-root-checksum')
  verify(sparse,encoded['encodedBytes'],root.stat().st_size,report['sha256'])
 with base.open('rb') as original,resource.open('rb') as artwork,sparse_path.open('rb') as sparse:
  if sha(original,base.stat().st_size)!=PUBLIC_BASE_SHA256:raise ValueError('pinned-public-base-checksum')
  old=inventory(original,base.stat().st_size)
  if len(old)!=35 or {i:old[i].name for i in (25,26,33,34)}!={25:'boot-resource.fex',26:'Vboot-resource.fex',33:'rootfs.fex',34:'Vrootfs.fex'}:raise ValueError('unexpected-public-container-layout')
  original.seek(old[20].offset)
  if root.stat().st_size>root_partition_capacity(original.read(old[20].size)):raise ValueError('root-exceeds-public-partition')
  if resource.stat().st_size!=old[25].size:raise ValueError('resource-size-change')
  original.seek(old[25].offset)
  asset=Path(__file__).parents[1]/'steve5150/static/startup-splash.bgra'
  expected_art,_=replacement(original.read(old[25].size),asset.read_bytes())
  if artwork.read()!=expected_art:raise ValueError('resource-pixels-or-metadata-differ')
  replacements={25:(artwork,resource.stat().st_size),33:(sparse,encoded['encodedBytes'])}
  if boot is not None:
   boot=Path(boot)
   if boot.is_symlink() or not boot.is_file() or boot.stat().st_size!=ACCEPTED_PORTAL_BOOT_BYTES:raise ValueError('accepted-kernel-prefix-size-required')
   boot_data=boot.read_bytes()
   if hashlib.sha256(boot_data).hexdigest()!=ACCEPTED_PORTAL_BOOT_SHA256:raise ValueError('accepted-kernel-prefix-pin-required')
   if report.get('acceptedKernelBootSha256')!=ACCEPTED_PORTAL_BOOT_SHA256 or report.get('acceptedKernelModulesVerified') is not True:raise ValueError('audited-kernel-and-modules-required')
   if old[31].name!='boot.fex' or old[32].name!='Vboot.fex':raise ValueError('unexpected-boot-container-entry')
   # Exact public prefix tested in W136; all other container entries retain
   # the public source bytes. No raw device or installed boot capture is used.
   replacements[31]=(io.BytesIO(boot_data),len(boot_data))
  for index,(stream,size) in list(replacements.items()):
   entry=old[index]
   # Reviewed v3 verification words are LE additive sums of stored payload bytes.
   stream.seek(0);wordsum=payload_word_sum(stream,type(entry)(entry.index,entry.name,entry.main_type,entry.sub_type,0,size,size))
   replacements[index+1]=(io.BytesIO(struct.pack('<I',wordsum)),4)
  with output.open('x+b') as target:
   total=repack(original,base.stat().st_size,target,replacements)
   new=inventory(target,total)
   for a,b in zip(old,new):
    if (a.index,a.name,a.main_type,a.sub_type)!=(b.index,b.name,b.main_type,b.sub_type):raise ValueError('directory-identity-changed')
    if a.index not in replacements:
     original.seek(a.offset);target.seek(b.offset)
     if a.size!=b.size or sha(original,a.stored_size)!=sha(target,b.stored_size):raise ValueError('preserved-public-component-mismatch')
   for index in (25,27,29,31,33):
    actual=payload_word_sum(target,new[index]);target.seek(new[index+1].offset)
    if target.read(4)!=struct.pack('<I',actual):raise ValueError('container-payload-verification-word')
   verify(View(target,new[33].offset,new[33].size),new[33].size,root.stat().st_size,report['sha256'])
   target.seek(0);container_sha=sha(target,total)
 result={'schema':1,'hardwareStatus':'UNTESTED-CANDIDATE','imageReady':False,'containerBytes':total,'sha256':container_sha,'expandedRootSha256':report['sha256'],'source':'public-base-and-clean-source-build','preservedBootCode':boot is None,'changedEntries':sorted(replacements),'ownerIdentityIncluded':False}
 output.with_suffix('.manifest.json').write_text(json.dumps(result,indent=2)+'\n')
 output.with_suffix('.sha256').write_text(container_sha+'  '+output.name+'\n')
 return result

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__)
 for name in ('base','root','resource','report','output'):parser.add_argument('--'+name,required=True)
 parser.add_argument('--boot',help='Exact W136 public tested kernel prefix; requires matching root audit')
 args=parser.parse_args();print(json.dumps(build(args.base,args.root,args.resource,args.report,args.output,args.boot),sort_keys=True))
