"""Offline board-specific kernel admission and boot packing. No device I/O."""
import hashlib,struct
from boot_candidate import repack

PUBLIC_BOOT_SHA256='52312d5a7d0e84abb492afde74107d709dc76f14b587c1eb991b1fb3c832068b'
PUBLIC_CONFIG_SHA256='a44029ff8fe7289b3658900009c44236dc1cd779055f98955c471b387679a2cc'
BOOT_CAPACITY=30*1024**2
RELEASE='4.9.191-steve-portal-candidate'
FEATURES={'CONFIG_NAMESPACES','CONFIG_UTS_NS','CONFIG_IPC_NS','CONFIG_USER_NS',
          'CONFIG_PID_NS','CONFIG_NET_NS','CONFIG_SECCOMP','CONFIG_SECCOMP_FILTER',
          'CONFIG_BPF_SYSCALL','CONFIG_CGROUP_BPF','CONFIG_SOCK_CGROUP_DATA'}

def sha(data):return hashlib.sha256(data).hexdigest()
def options(data):
    lines=data.decode('ascii').splitlines();result={}
    for line in lines:
        if line.startswith('CONFIG_') and '=' in line:
            key,value=line.split('=',1)
            if key in result:raise ValueError('duplicate-kernel-option')
            result[key]=value
    return result

def config_delta(original,candidate):
    before,after=options(original),options(candidate)
    changed={key for key in before.keys()|after.keys() if before.get(key)!=after.get(key)}
    if changed-FEATURES-{'CONFIG_LOCALVERSION'}:raise ValueError('unreviewed-kernel-config-change')
    if any(after.get(key)!='y' for key in FEATURES):raise ValueError('browser-kernel-feature-missing')
    if after.get('CONFIG_LOCALVERSION')!='"-steve-portal-candidate"':raise ValueError('separate-candidate-release-required')
    if after.get('CONFIG_LOCALVERSION_AUTO')!='n' and 'CONFIG_LOCALVERSION_AUTO' in after:raise ValueError('automatic-release-suffix-refused')
    return sorted(changed)

def image_info(image):
    if len(image)<64 or image[56:60]!=b'ARM\x64':raise ValueError('arm64-image-required')
    text_offset,declared,flags=struct.unpack_from('<QQQ',image,8)
    # arm64 Image's image_size includes the zero-initialized region and can be
    # larger than the stored file. Do not truncate it to the file length.
    if not len(image)<=declared<=64*1024**2 or flags&1:raise ValueError('unexpected-arm64-image-header')
    return {'storedBytes':len(image),'declaredBytes':declared,'textOffset':text_offset,'flags':flags}

def pack(public_boot,kernel,original_config,candidate_config,capacity):
    if sha(public_boot)!=PUBLIC_BOOT_SHA256:raise ValueError('public-boot-pin-mismatch')
    if sha(original_config)!=PUBLIC_CONFIG_SHA256:raise ValueError('public-kernel-config-pin-mismatch')
    if type(capacity) is not int or capacity!=BOOT_CAPACITY:raise ValueError('verified-board-capacity-required')
    delta=config_delta(original_config,candidate_config);info=image_info(kernel)
    old_size=struct.unpack_from('<I',public_boot,8)[0];page=struct.unpack_from('<I',public_boot,36)[0]
    original=image_info(public_boot[page:page+old_size])
    if (info['textOffset'],info['flags'])!=(original['textOffset'],original['flags']):raise ValueError('arm64-boot-convention-changed')
    # The public fex stores only used pages, not all 30 MiB of bootA. Preserve
    # every original byte and supply only zero padding for the known capacity.
    result=repack(public_boot+b'\0'*(capacity-len(public_boot)),kernel)
    if result[12:576]!=public_boot[12:576] or result[608:page]!=public_boot[608:page]:raise ValueError('boot-metadata-not-preserved')
    old_ramdisk=page+(old_size+page-1)//page*page
    new_ramdisk=page+(len(kernel)+page-1)//page*page
    size=struct.unpack_from('<I',public_boot,16)[0]
    if result[new_ramdisk:new_ramdisk+size]!=public_boot[old_ramdisk:old_ramdisk+size]:raise ValueError('ramdisk-changed')
    return result,{'kernelHeader':info,'configChanges':delta,'bootSettingsPreserved':True,
                   'ramdiskPreserved':True,'bootBytes':len(result),'capacityBytes':capacity,
                   'hardwareTested':False,'installed':False}
