import sys,struct,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'network-pilot'))
from kernel_candidate import config_delta,image_info,FEATURES

class KernelCandidateTests(unittest.TestCase):
 def candidate(self):return ('\n'.join(key+'=y' for key in FEATURES)+'\nCONFIG_LOCALVERSION="-steve-portal-candidate"\nCONFIG_ARM64=y\n').encode()
 def test_only_reviewed_features_and_separate_release_allowed(self):
  self.assertEqual(len(config_delta(b'CONFIG_ARM64=y\nCONFIG_LOCALVERSION=""\n',self.candidate())),12)
 def test_driver_or_filesystem_change_refused(self):
  for name in ('CONFIG_FB','CONFIG_EXT4_FS','CONFIG_WLAN'):
   with self.assertRaises(ValueError):config_delta((name+'=y\n').encode(),self.candidate())
 def test_required_feature_and_separate_release_mandatory(self):
  for key in FEATURES:
   with self.assertRaises(ValueError):config_delta(b'CONFIG_ARM64=y\n',self.candidate().replace((key+'=y').encode(),(key+'=n').encode()))
  with self.assertRaises(ValueError):config_delta(b'CONFIG_ARM64=y\n',self.candidate().replace(b'-steve-portal-candidate',b''))
 def test_duplicate_option_refused(self):
  with self.assertRaises(ValueError):config_delta(b'',self.candidate()+b'CONFIG_ARM64=n\n')
 def test_zero_initialized_image_region_is_not_mistaken_for_truncation(self):
  data=bytearray(128);data[56:60]=b'ARM\x64';struct.pack_into('<QQQ',data,8,0x80000,4096,0)
  self.assertEqual(image_info(data)['declaredBytes'],4096)
 def test_bad_image_sizes_and_architecture_refused(self):
  for declared in (0,63,65*1024**2):
   data=bytearray(128);data[56:60]=b'ARM\x64';struct.pack_into('<QQQ',data,8,0x80000,declared,0)
   with self.assertRaises(ValueError):image_info(data)
  with self.assertRaises(ValueError):image_info(b'\0'*128)

if __name__=='__main__':unittest.main()
