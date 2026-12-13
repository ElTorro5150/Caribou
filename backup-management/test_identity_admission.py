"""New-format restore admission with newly generated synthetic keys only."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from bundle import create
from identity_recovery import make_bundle, CA_BASE, SSH_PRIVATE, SSH_PUBLIC
from restore_policy import admit
from test_restore_policy import row


@unittest.skipUnless(os.name == 'posix', 'actual Linux crypto tools')
class AdmissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix='steve-backup-identity-synthetic-')
        cls.root=Path(cls.temp.name)
        def run(*args):subprocess.run(args,cwd=cls.root,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
        run('/usr/bin/ssh-keygen','-q','-t','ed25519','-N','','-f','ssh-key')
        run('/usr/bin/openssl','ecparam','-name','prime256v1','-genkey','-noout','-out','root.key')
        run('/usr/bin/openssl','req','-new','-x509','-key','root.key','-out','root.crt','-subj','/CN=Synthetic Backup Root','-days','1','-addext','basicConstraints=critical,CA:TRUE')
        run('/usr/bin/openssl','req','-new','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes','-keyout','intermediate.key','-out','intermediate.csr','-subj','/CN=Synthetic Backup Intermediate')
        (cls.root/'extensions').write_text('basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\n')
        run('/usr/bin/openssl','x509','-req','-in','intermediate.csr','-CA','root.crt','-CAkey','root.key','-CAcreateserial','-out','intermediate.crt','-days','1','-extfile','extensions')
        files={SSH_PRIVATE:(cls.root/'ssh-key').read_bytes(),SSH_PUBLIC:(cls.root/'ssh-key.pub').read_bytes()}
        files.update({CA_BASE+name:(cls.root/name).read_bytes() for name in ('root.crt','root.key','intermediate.crt','intermediate.key')})
        raw,cls.selection=make_bundle('synthetic',files,[row(counter=2)])
        cls.archive=cls.root/'snapshot.tar'
        cls.summary=create(cls.archive,{'identity.json':raw,'identity-selection.json':json.dumps(cls.selection).encode(),
            'photos/synthetic.jpg':b'synthetic-only','settings/slideshow.json':b'{"interval":30}'})

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_actual_ca_chain_and_ssh_pairs_admit_without_resetting_current_security(self):
        result=admit(self.archive,self.summary['sha256'],self.selection,[row(counter=99,revoked=70)],'synthetic')
        self.assertEqual(result['summary']['photoCount'],1)
        self.assertEqual(result['credentials'][0]['sign_count'],99)
        self.assertEqual(result['credentials'][0]['revoked_at'],70)
        self.assertEqual(result['settings']['slideshow.json']['interval'],30)
        self.assertEqual(set(result),{'summary','credentials','settings','photos'})

    def test_other_frame_and_other_hostname_refused(self):
        for current,hostname in [({**self.selection,'caSha256':'0'*64},'synthetic'),(self.selection,'other')]:
            with self.assertRaises(ValueError):admit(self.archive,self.summary['sha256'],current,[] ,hostname)


if __name__=='__main__':unittest.main()
