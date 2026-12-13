"""Actual systemd mount-namespace regression with synthetic, public paths only."""
import os,subprocess,tempfile,unittest,uuid
from pathlib import Path

@unittest.skipUnless(getattr(os,'geteuid',lambda:-1)()==0 and Path('/run/systemd/system').is_dir(),
                     'Requires actual Linux root and systemd')
class TouchWakeNamespaceTests(unittest.TestCase):
    def test_optional_backup_path_starts_missing_and_remains_inaccessible_when_present(self):
        unit=(Path(__file__).parents[1]/'steve-touch-wake.service').read_text()
        self.assertIn('InaccessiblePaths=/srv/assets -/mnt/frameos /srv/frameos/state',unit)
        with tempfile.TemporaryDirectory(prefix='steve-touch-namespace-',dir='/run') as directory:
            root=Path(directory);root.chmod(0o755);target=root/'backup'
            def trial(optional):
                return subprocess.run(['/usr/bin/systemd-run','--quiet','--wait','--pipe','--collect',
                    '--unit=steve-touch-namespace-'+uuid.uuid4().hex,
                    '--property=User=sonic','--property=NoNewPrivileges=yes',
                    '--property=CapabilityBoundingSet=',
                    '--property=InaccessiblePaths='+('-' if optional else '')+str(target),
                    '/usr/bin/python3','-I','-B','-c',
                    'import os,sys; sys.exit(1 if os.access(sys.argv[1],os.R_OK) else 0)',str(target)],
                    capture_output=True,text=True,timeout=30)
            original=trial(False)
            self.assertNotEqual(original.returncode,0,'Mandatory absent path must reproduce startup failure')
            missing=trial(True)
            self.assertEqual(missing.returncode,0,missing.stderr)
            target.mkdir(mode=0o755);(target/'public-fixture').write_text('synthetic')
            present=trial(True)
            self.assertEqual(present.returncode,0,present.stderr)

if __name__=='__main__':unittest.main()
