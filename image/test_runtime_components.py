"""Build-time component I/O must retain private-file and metadata bounds."""
import os
from pathlib import Path
import sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).parent))
from firstboot_files import Files
import select_runtime_components as components

@unittest.skipUnless(sys.platform=='linux' and os.geteuid()==0,'Linux root file guards')
class ComponentIO(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
  (self.root/components.PREFIX/'drivers').mkdir(parents=True)
  self.tree=Files(self.root)
 def tearDown(self):self.tree.close();self.temp.cleanup()
 def test_elf_bound_does_not_relax_metadata_bound(self):
  data=b'x'*300000
  elf=components.PREFIX+'drivers/fixture.so'
  (self.root/elf).write_bytes(data)
  self.assertEqual(components.read_file(self.tree,elf),data)
  (self.root/'metadata.json').write_bytes(data)
  with self.assertRaises(AssertionError):components.read_file(self.tree,'metadata.json')
 def test_symlink_and_hardlink_refuse_before_replacement(self):
  target=self.root/'original';target.write_bytes(b'keep')
  (self.root/'alias').symlink_to(target)
  with self.assertRaises(OSError):components.write_file(self.tree,'alias',b'changed',0o600)
  self.assertEqual(target.read_bytes(),b'keep')
  (self.root/'alias').unlink();os.link(target,self.root/'alias')
  with self.assertRaises(AssertionError):components.write_file(self.tree,'alias',b'changed',0o600)
  self.assertEqual(target.read_bytes(),b'keep')
 def test_atomic_replacement_preserves_requested_private_mode(self):
  components.write_file(self.tree,'metadata.json',b'first',0o600)
  components.write_file(self.tree,'metadata.json',b'second',0o600)
  self.assertEqual(components.read_file(self.tree,'metadata.json'),b'second')
  self.assertEqual((self.root/'metadata.json').stat().st_mode&0o777,0o600)
  self.assertFalse(list(self.root.glob('.steve-components-*')))

if __name__=='__main__':unittest.main()
