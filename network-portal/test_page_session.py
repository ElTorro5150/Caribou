import hashlib,json,os,secrets,subprocess,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
import page_session as page

class PageStartTests(unittest.TestCase):
    def test_pi_gateway_starts_at_login_without_typing(self):
        manager=Mock();manager.property.side_effect=['http://network-test.debian.org/nm','/ip4','10.42.0.1']
        self.assertEqual(page.starting_uri(SimpleNamespace(device='/device'),manager),'http://status.client/login')
        self.assertEqual(manager.property.call_args_list[1].args,('/device',page.NM+'.Device','Ip4Config'))
    def test_other_gateway_retains_network_probe(self):
        manager=Mock();manager.property.side_effect=['http://network-test.debian.org/nm','/ip4','192.168.4.1']
        self.assertEqual(page.starting_uri(SimpleNamespace(device='/device'),manager),'http://network-test.debian.org/nm')
    def test_ipv6_only_network_retains_network_probe(self):
        manager=Mock();manager.property.side_effect=['http://network-test.debian.org/nm','/']
        self.assertEqual(page.starting_uri(SimpleNamespace(device='/device'),manager),'http://network-test.debian.org/nm')

class PagePlanTests(unittest.TestCase):
    def test_nonroot_or_missing_nnp_refused_before_code_device_or_claim_access(self):
        for uid,flag in [(1000,1),(0,0)]:
            with patch.object(page.os,'geteuid',return_value=uid),patch.object(page.ctypes,'CDLL',return_value=SimpleNamespace(prctl=lambda *args:flag)),patch.object(page,'admitted_code') as code,patch.object(page.display,'hardware_nodes') as devices:
                with self.assertRaises(ValueError):page.preflight(lambda:True)
                code.assert_not_called();devices.assert_not_called()
    def test_other_unit_cannot_take_display_even_as_root(self):
        with patch.object(page.os,'geteuid',return_value=0),patch.object(page.ctypes,'CDLL',return_value=SimpleNamespace(prctl=lambda *args:1)),patch.object(page.Path,'read_text',return_value='0::/wrong-session'),patch.object(page,'admitted_code') as code:
            with self.assertRaisesRegex(ValueError,'independently-recovered'):page.preflight(lambda:True)
            code.assert_not_called()
    def test_private_egress_mount_is_authenticated_before_plan_and_never_control_socket(self):
        lease=SimpleNamespace(path=Path('/run/steve-portal-broker/egress-'+'a'*48+'.sock'),check=Mock())
        args=page.client_plan(Path('/run/public-page-fixture'),lease)
        lease.check.assert_called_once()
        self.assertEqual(args[:4],['/usr/sbin/runuser','-u','steve-portal','--'])
        self.assertIn('/run/public-page-fixture/egress.sock',args)
        self.assertNotIn(str(lease.path),args)
        self.assertIn('/run/steve-portal-egress.sock',args)
        self.assertNotIn('/run/steve-portal-control.sock',args)
        self.assertIn('/run/public-page-fixture/page_client.py',args)
        self.assertNotIn('CAP_NET_RAW',args)
    def test_revoked_lease_cannot_construct_browser_plan(self):
        lease=SimpleNamespace(check=Mock(side_effect=ValueError('revoked')))
        with self.assertRaisesRegex(ValueError,'revoked'):page.client_plan(Path('/run/public-page'),lease)
    def test_only_typed_successful_done_is_accepted(self):
        good=b'STEVE_PORTAL_PAGE_RESULT {"done":true,"failed":false,"expired":false}\n'
        self.assertTrue(page.page_result(good,0)['done'])
        for data,code in [(good,2),(b'no result',0),(good.replace(b'true',b'false'),0),
            (good.replace(b'false',b'true'),0),(good.replace(b'true',b'1'),0)]:
            with self.assertRaises(ValueError):page.page_result(data,code)
    def test_xorg_capture_drains_large_output_and_keeps_only_bounded_tail(self):
        child=subprocess.Popen([sys.executable,'-c',"import sys;sys.stdout.buffer.write(b'a'*200000+b'END')"],stdout=subprocess.PIPE)
        capture=page.BoundedCapture(child.stdout);child.wait(timeout=5);result=capture.finish()
        self.assertEqual(len(result),65536);self.assertTrue(result.endswith(b'END'))
    def test_browser_monitor_drains_both_pipes_with_bounded_buffers(self):
        child=subprocess.Popen([sys.executable,'-c',"import sys;sys.stdout.buffer.write(b'a'*100000);sys.stderr.buffer.write(b'b'*100000)"],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            output=page.supervise(child,SimpleNamespace(poll=lambda:None),SimpleNamespace(check=lambda:True),lambda:True)
            self.assertEqual(len(output['stdout']),65536);self.assertEqual(len(output['stderr']),65536)
        finally:
            child.wait(timeout=5);child.stdout.close();child.stderr.close()

@unittest.skipUnless(os.name=='posix' and os.geteuid()==0,'root renderer manifest fixtures')
class PageManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir='/root');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.patch=patch.object(page,'CODE',self.root);self.patch.start();self.addCleanup(self.patch.stop)
        self.files={}
        for name in page.BROWSER_FILES:
            data=('# Public fixture '+name+'\n').encode();(self.root/name).write_bytes(data);self.files[name]=hashlib.sha256(data).hexdigest()
        self.value={'schema':1,'source':'a'*40,'files':self.files}
        self.save()
    def save(self):(self.root/'renderer-files.json').write_text(json.dumps(self.value))
    def test_exact_manifest_copies_only_unprivileged_files_even_if_controller_code_exists(self):
        (self.root/'native_controller.py').write_text('# privileged authority fixture excluded')
        result=page.admitted_code();self.assertEqual(set(result),page.BROWSER_FILES);self.assertNotIn('native_controller.py',result)
    def test_manifest_extra_authority_or_changed_source_is_refused(self):
        self.value['files']['native_controller.py']='b'*64;self.save()
        with self.assertRaises(ValueError):page.admitted_code()
        del self.value['files']['native_controller.py'];self.save()
        (self.root/'renderer.py').write_text('# changed')
        with self.assertRaises(ValueError):page.admitted_code()

class EgressMountTests(unittest.TestCase):
    def test_host_namespace_refused_before_file_or_mount_operations(self):
        mount=page.EgressMount(Path('/run/public-page-fixture'),SimpleNamespace(check=Mock()))
        with patch.object(page.os,'readlink',return_value='mnt:[same-host]'),patch.object(page.os,'open') as opened,patch.object(page.subprocess,'run') as command:
            with self.assertRaisesRegex(ValueError,'private-native-mount'):mount.open()
            opened.assert_not_called();command.assert_not_called();mount.lease.check.assert_not_called()
    def test_shared_root_mount_refused_before_file_or_mount_operations(self):
        mount=page.EgressMount(Path('/run/public-page-fixture'),SimpleNamespace(check=Mock()))
        with patch.object(page.os,'readlink',side_effect=['mnt:[unit]','mnt:[host]']),patch.object(page.Path,'read_text',return_value='20 1 0:1 / / rw shared:3 - tmpfs tmpfs rw'),patch.object(page.os,'open') as opened,patch.object(page.subprocess,'run') as command:
            with self.assertRaisesRegex(ValueError,'nonpropagating'):mount.open()
            opened.assert_not_called()
            command.assert_called_once_with(['/usr/bin/mount','--make-rprivate','/'],check=True,capture_output=True,timeout=5)
    def test_only_separate_namespace_is_privatized_and_verified(self):
        with patch.object(page.os,'readlink',side_effect=['mnt:[unit]','mnt:[host]']),patch.object(page.Path,'read_text',return_value='20 1 0:1 / / rw - tmpfs tmpfs rw'),patch.object(page.subprocess,'run') as command:
            page.private_mount_namespace()
            command.assert_called_once_with(['/usr/bin/mount','--make-rprivate','/'],check=True,capture_output=True,timeout=5)
    def test_replaced_endpoint_is_never_unmounted(self):
        mount=page.EgressMount(Path('/run/public-page-fixture'),SimpleNamespace(inode=(1,2)))
        mount.mounted=True
        with patch.object(page.Path,'lstat',return_value=SimpleNamespace(st_mode=0o140666,st_dev=1,st_ino=3)),patch.object(page.subprocess,'run') as command:
            with self.assertRaisesRegex(ValueError,'refuse-unmounting'):mount.close()
            command.assert_not_called()
    def test_unowned_placeholder_is_never_removed(self):
        mount=page.EgressMount(Path('/run/public-page-fixture'),object());mount.placeholder=(1,2)
        with patch.object(page.Path,'lstat',return_value=SimpleNamespace(st_mode=0o100000,st_dev=1,st_ino=3,st_uid=0)),patch.object(page.Path,'unlink') as unlink:
            with self.assertRaisesRegex(ValueError,'owned-egress-placeholder'):mount.close()
            unlink.assert_not_called()

@unittest.skipUnless(os.name=='posix' and os.geteuid()==0,'root exact page-runtime cleanup fixtures')
class PageSecretCleanupTests(unittest.TestCase):
    def setUp(self):
        self.directory=Path('/run')/('steve-portal-page-'+secrets.token_hex(16));self.directory.mkdir(mode=0o710)
        self.addCleanup(self.directory.rmdir)
        self.info=self.directory.stat();self.inode=(self.info.st_dev,self.info.st_ino)
        for name in ('xauth','page.json','xserver.log'):
            path=self.directory/name;path.write_bytes(b'public synthetic fixture');path.chmod(0o600)
            self.addCleanup(path.unlink,missing_ok=True)
    def test_only_current_runtime_secrets_removed_and_private_diagnostics_retained(self):
        page.remove_secrets(self.directory,self.inode)
        self.assertFalse((self.directory/'xauth').exists());self.assertFalse((self.directory/'page.json').exists())
        self.assertTrue((self.directory/'xserver.log').exists())
    def test_changed_inode_or_symlink_does_not_remove_any_file(self):
        with self.assertRaises(ValueError):page.remove_secrets(self.directory,(self.inode[0],self.inode[1]+1))
        self.assertTrue((self.directory/'xauth').exists())
        (self.directory/'xauth').unlink();(self.directory/'xauth').symlink_to('/etc/passwd')
        with self.assertRaises(OSError):page.remove_secrets(self.directory,self.inode)
        self.assertTrue((self.directory/'xauth').is_symlink())

if __name__=='__main__':unittest.main()
