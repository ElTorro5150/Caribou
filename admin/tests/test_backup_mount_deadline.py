"""Real systemd regression: provisioning wait must not consume mount deadlines."""
import os,subprocess,unittest,uuid
from pathlib import Path

@unittest.skipUnless(hasattr(os,'geteuid') and os.geteuid()==0 and Path('/run/systemd/system').is_dir(),'requires root and running systemd')
class MountDeadlineTests(unittest.TestCase):
 def test_dependency_wait_is_excluded_but_running_job_remains_bounded(self):
  directory=Path('/run/systemd/system');prefix='steve-backup-deadline-test-'+uuid.uuid4().hex[:10];names=[]
  def run(*args,check=True):return subprocess.run(args,check=check,capture_output=True,text=True,timeout=15)
  def put(name,text):
   with (directory/name).open('x') as f:f.write(text)
   names.append(name)
  try:
   for variant in ['old','fixed','bounded']:
    dependency=prefix+'-'+variant+'-wait.service';unit=prefix+'-'+variant+'.service'
    put(dependency,'[Service]\nType=oneshot\nExecStart=/bin/sleep 2\n')
    timeout='JobTimeoutSec=1s' if variant=='old' else 'JobRunningTimeoutSec=1s'
    put(unit,f'[Unit]\nRequires={dependency}\nAfter={dependency}\n{timeout}\n[Service]\nType=oneshot\nExecStart=/bin/'+('sleep 3' if variant=='bounded' else 'true')+'\n')
   run('systemctl','daemon-reload')
   self.assertNotEqual(run('systemctl','start',prefix+'-old.service',check=False).returncode,0)
   self.assertEqual(run('systemctl','start',prefix+'-fixed.service',check=False).returncode,0)
   self.assertNotEqual(run('systemctl','start',prefix+'-bounded.service',check=False).returncode,0)
  finally:
   for name in names:run('systemctl','stop',name,check=False)
   for name in names:(directory/name).unlink()
   run('systemctl','daemon-reload')

if __name__=='__main__':unittest.main()
