"""Compile the exact Debian helper's probe branch against regular-file fixtures.

No hardware, mount, root authority or network is used. The readlink wrapper only
maps the fixed sysfs query to the test's symlink; the original C stays intact.
"""
import hashlib,os,shutil,subprocess,tempfile,unittest
from pathlib import Path

@unittest.skipUnless(os.name=='posix' and shutil.which('cc'),'Linux C compiler driver-source regression')
class DriverMetadataTests(unittest.TestCase):
    def test_exact_debian_helper_requires_non_pci_link_but_not_target_tree(self):
        source=Path(__file__).parent/'test-fixtures/debian-fbdev-open.c.txt'
        original=source.read_bytes()
        self.assertEqual(hashlib.sha256(original).hexdigest(),'75bbbeb26ac511aaaf659ad071f2b708e6361e5cc7cae1b2544693ecbdfb3bf6')
        prefix=r"""#define _GNU_SOURCE
#include <linux/fb.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <limits.h>
static const char *fixture_link;
static ssize_t fixture_readlink(const char *path,char *buf,size_t size) {
 if(strcmp(path,"/sys/class/graphics/fb0")){errno=EINVAL;return -1;}
 return readlink(fixture_link,buf,size);
}
#define readlink fixture_readlink
#define X_ERROR 0
#define xf86DrvMsg(...) ((void)0)
#define xnfalloc malloc
"""
        suffix=r"""
int main(int argc,char **argv) {
 if(argc!=3)return 4;
 fixture_link=argv[2];int fd=fbdev_open(-1,argv[1],NULL);
 if(fd<0)return 3;close(fd);return 0;
}
"""
        with tempfile.TemporaryDirectory() as temporary:
            folder=Path(temporary);code=folder/'probe.c';binary=folder/'probe';device=folder/'fb0';link=folder/'link'
            device.write_bytes(b'public regular-file framebuffer-open fixture')
            code.write_bytes(prefix.encode()+original+suffix.encode())
            subprocess.run(['cc',str(code),'-o',str(binary)],check=True,capture_output=True,timeout=30)
            for name,target,expected in [('missing',None,3),('pci','../../devices/pci0000:00/fb0',3),('platform','../../devices/platform/soc/6000000.disp/graphics/fb0',0)]:
                with self.subTest(name=name):
                    link.unlink(missing_ok=True)
                    if target:link.symlink_to(target)
                    result=subprocess.run([str(binary),str(device),str(link)],capture_output=True,timeout=5)
                    self.assertEqual(result.returncode,expected)
                    self.assertFalse(link.exists()) # No hardware target tree is exposed.

if __name__=='__main__':
    if not shutil.which('cc'):raise SystemExit('C compiler required for this explicit regression')
    unittest.main()
