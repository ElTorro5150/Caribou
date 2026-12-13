"""Read-only full root image and free-block privacy audit using e2fsprogs maps."""
import hashlib,json,re,subprocess,tempfile
from collections import Counter
from pathlib import Path
IMAGE=Path('/root/steve-final-rootfs-v2.img')
STATUS=Path('/root/final-root-privacy-v2.status')
PEM_BLOCK=re.compile(rb'-----BEGIN ((?:[A-Z0-9]+ )?PRIVATE KEY)-----\r?\n(?:[A-Za-z0-9+/=]+\r?\n)+-----END \1-----\r?\n')

def free_ranges(text):
 header=re.search(r'^Free blocks:\s+(\d+)\s*$',text,re.M)
 if not header:raise ValueError('missing-free-block-total')
 ranges=[]
 for line in text.splitlines():
  if not line.startswith('  Free blocks:'):continue
  value=line.split(':',1)[1].strip()
  if not value:continue
  for token in value.split(','):
   token=token.strip()
   if not re.fullmatch(r'\d+(?:-\d+)?',token):raise ValueError('unsupported-free-block-list')
   bounds=[int(x) for x in token.split('-')];first=bounds[0];last=bounds[-1]
   if last<first:raise ValueError('invalid-free-block-range')
   ranges.append((first,last))
 ranges.sort()
 if any(left[1]>=right[0] for left,right in zip(ranges,ranges[1:])):raise ValueError('overlapping-free-block-ranges')
 if sum(last-first+1 for first,last in ranges)!=int(header[1]):raise ValueError('incomplete-free-block-map')
 return ranges

def verify_selftest_matches(headers,key_hashes,policy):
 if headers!=set(key_hashes) or Counter(key_hashes.values())!=Counter(policy['publicSelfTestKeySha256']):raise ValueError('unexpected-private-key-material-needs-review')


def main():
 unit=subprocess.check_output(['systemctl','show','steve-final-root-population-v2.service','-p','ActiveState','-p','Result'],text=True)
 if 'ActiveState=inactive' not in unit or 'Result=success' not in unit:raise ValueError('finished-validation-required')
 if Path('/root/final-rootfs-v2.status').read_text().strip()!='FRESH_ROOT_POPULATED_METADATA_COMPARED_PRIVACY_GATES_FSCK_PASS_NOT_HARDWARE_BOOT':raise ValueError('validated-final-root-required')
 if IMAGE.is_symlink() or IMAGE.stat().st_size!=4*1024**3:raise ValueError('unexpected-final-image')
 STATUS.write_text('READING_E2FSPROGS_FREE_BLOCK_MAP\n')
 result=subprocess.run(['dumpe2fs',str(IMAGE)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,text=True)
 ranges=free_ranges(result.stdout)
 blocksize=int(re.search(r'^Block size:\s+(\d+)\s*$',result.stdout,re.M)[1])
 blocks=int(re.search(r'^Block count:\s+(\d+)\s*$',result.stdout,re.M)[1])
 if blocksize!=4096 or blocksize*blocks!=IMAGE.stat().st_size:raise ValueError('unexpected-map-geometry')
 STATUS.write_text('VERIFYING_ALL_UNALLOCATED_BLOCKS_ARE_ZERO\n')
 with IMAGE.open('rb') as stream:
  for first,last in ranges:
   if first<0 or last>=blocks:raise ValueError('free-range-outside-image')
   stream.seek(first*blocksize);remaining=(last-first+1)*blocksize
   while remaining:
    data=stream.read(min(8*1024**2,remaining))
    if not data or data.count(0)!=len(data):raise ValueError('nonzero-unallocated-block')
    remaining-=len(data)
 STATUS.write_text('SCANNING_COMPLETE_IMAGE_FOR_EMBEDDED_PRIVATE_KEY_MATERIAL\n')
 # The essential signed crypto library includes six public known-answer keys.
 # Exact upstream blocks and the entire package binary are independently pinned;
 # this is not a general allowance for keys from public files or owner state.
 policy=json.loads(Path(__file__).with_name('crypto-selftest-policy.json').read_bytes())
 if not policy['installedPackageMd5Matches'] or not policy['upstreamKnownAnswerTestBlocksMatchExactly'] or policy['keyBlockCount']!=6:raise ValueError('invalid-public-selftest-policy')
 with tempfile.TemporaryDirectory(prefix='final-library-proof-') as temp:
  subprocess.run(['mount','-o','loop,ro,noload,nodev,nosuid',str(IMAGE),temp],check=True)
  try:
   library=Path(temp)/policy['publicLibraryRelativePath']
   if library.is_symlink() or not library.is_file():raise ValueError('unexpected-crypto-library')
   with library.open('rb') as inp:library_sha=hashlib.file_digest(inp,'sha256').hexdigest()
   if library_sha!=policy['librarySha256']:raise ValueError('public-crypto-library-drift')
  finally:subprocess.run(['umount',temp],check=True)
 pattern=re.compile(rb'-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----\r?\n[A-Za-z0-9+/=]{40,}\r?\n')
 full=PEM_BLOCK
 digest=hashlib.sha256();tail=b'';position=0;headers=set();key_hashes={}
 with IMAGE.open('rb') as stream:
  while True:
   data=stream.read(8*1024**2)
   if not data:break
   digest.update(data);window=tail+data;offset=position-len(tail)
   for match in pattern.finditer(window):headers.add(offset+match.start())
   for match in full.finditer(window):key_hashes[offset+match.start()]=hashlib.sha256(match[0]).hexdigest()
   position+=len(data);tail=data[-16384:]
 Path('/root/final-root-key-classification-v2.json').write_text(json.dumps({'headerCount':len(headers),'completeBlockCount':len(key_hashes),'knownBlockCount':sum(value in policy['publicSelfTestKeySha256'] for value in key_hashes.values()),'unexpectedBlockCount':sum(value not in policy['publicSelfTestKeySha256'] for value in key_hashes.values())})+'\n')
 verify_selftest_matches(headers,key_hashes,policy)
 report={'schema':1,'imageBytes':IMAGE.stat().st_size,'sha256':digest.hexdigest(),'freeBlocksVerifiedZero':sum(b-a+1 for a,b in ranges),'blockSize':blocksize,'completeImagePrivateKeyMaterialMatches':len(headers),'unexpectedPrivateKeyMaterialMatches':0,'documentedPublicSelfTestVectorMatches':6,'publicCryptoLibraryChecksumMatches':True,'selfTestPrimarySource':policy['source'],'freshPopulation':True,'ownerStateGatesPassed':True,'hardwareBootTested':False,'imageReady':False}
 Path('/root/final-root-privacy-v2.json').write_text(json.dumps(report,indent=2)+'\n')
 STATUS.write_text('FRESH_ROOT_RAW_AND_FREE_BLOCK_PRIVACY_PASS_NOT_HARDWARE_BOOT\n')
 print('PASS: all unallocated blocks zero; whole raw image contains ONLY six exact upstream known-answer vectors in checksum-pinned crypto library, no additional key material')
 # Produce an export transport artifact only after all preceding gates.
 compressed=Path('/root/steve-clean-rootfs-v2-UNTESTED.img.zst')
 if compressed.exists():raise ValueError('existing-export-artifact-refused')
 STATUS.write_text('COMPRESSING_VALIDATED_PUBLIC_ROOT_FOR_EXPORT\n')
 subprocess.run(['zstd','-3','-T2','--no-progress',str(IMAGE),'-o',str(compressed)],check=True)
 with compressed.open('rb') as stream:compressed_sha=hashlib.file_digest(stream,'sha256').hexdigest()
 report['compressedBytes']=compressed.stat().st_size;report['compressedSha256']=compressed_sha
 Path('/root/final-root-privacy-v2.json').write_text(json.dumps(report,indent=2)+'\n')
 STATUS.write_text('FRESH_ROOT_PRIVACY_PASS_COMPRESSED_EXPORT_READY_NOT_HARDWARE_BOOT\n')
 print('PASS: validated clean root transport artifact compressed; not a flashable container or hardware acceptance')

if __name__=='__main__':
 try:main()
 except BaseException:
  STATUS.write_text('FAILED_FINAL_ROOT_PRIVACY_OR_COMPRESSION_NEEDS_REVIEW\n');raise
