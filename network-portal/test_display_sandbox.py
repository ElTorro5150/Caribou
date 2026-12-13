import os,stat,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import display_sandbox as display
import display_exec

class DisplayPlanTests(unittest.TestCase):
    def test_server_gets_private_namespaces_specific_devices_and_no_owner_roots(self):
        nodes={'/dev/fb0':'/dev/fb0','/dev/tty0':'/dev/tty0','/dev/tty8':'/dev/tty8','/dev/input/portal-touch':'/dev/input/event3'}
        with patch.object(display,'hardware_nodes',return_value=nodes):args=display.physical_plan('/run/public-display-fixture')
        for option in ['--unshare-pid','--unshare-net','--unshare-ipc','--unshare-uts','--clearenv','--cap-drop']:self.assertIn(option,args)
        self.assertNotIn('--unshare-user',args) # TTY authority is in the host user namespace, then strictly dropped.
        self.assertNotIn('CAP_SYS_ADMIN',display.BOOTSTRAP_CAPS)
        self.assertNotIn('CAP_NET_RAW',display.BOOTSTRAP_CAPS)
        self.assertIn('/sys/class/graphics/fb0',args)
        self.assertIn(display.FRAMEBUFFER_SYSFS_LINK,args)
        binds=[tuple(args[i+1:i+3]) for i,a in enumerate(args) if a in ('--ro-bind','--bind','--dev-bind')]
        self.assertTrue(all(source not in ['/','/proc','/sys','/run','/home','/root','/srv','/mnt','/etc','/dev'] for source,target in binds))
        self.assertEqual([pair for pair in binds if pair[0].startswith('/dev/')],[(source,destination) for destination,source in nodes.items()])
        self.assertEqual(args[-5:-1],['--','/usr/bin/python3','-I','-B'])
        self.assertEqual(args[-1],'/app/display_exec.py')
    def test_xorg_config_has_no_autodiscovery_or_other_inputs(self):
        self.assertIn(b'"AutoAddDevices" "false"',display.CONFIG)
        self.assertIn(b'"AutoAddGPU" "false"',display.CONFIG)
        self.assertIn(b'"/dev/input/portal-touch"',display.CONFIG)
        self.assertNotIn(b'/dev/input/event',display.CONFIG)
        self.assertNotIn(b'libinput',display.CONFIG)
        self.assertIn(b'Option "IgnoreRelativeAxes" "true"',display.CONFIG)
        self.assertIn(b'Option "IgnoreAbsoluteAxes" "false"',display.CONFIG)
    def test_detailed_xorg_diagnostics_use_captured_stderr_without_extra_mounts_or_capabilities(self):
        with patch.object(display_exec,'drop_display_role') as drop,patch.object(display_exec.os,'execve') as execute:
            display_exec.main()
        drop.assert_called_once()
        program,arguments,environment=execute.call_args.args
        self.assertEqual(program,'/usr/lib/xorg/Xorg')
        index=arguments.index('-verbose');self.assertEqual(arguments[index+1],'9')
        self.assertEqual(arguments[arguments.index('-nolisten')+1],'tcp')
        self.assertEqual(display_exec.DISPLAY_CAPS,(1<<1)|(1<<26))
    def hardware(self,*,names=('gt9xxnew_ts',),owner=0,node_mode=stat.S_IFCHR|0o660,wrong_device=False,framebuffer_link=None,framebuffer_dev='29:0'):
        entries=[Path('/sys/class/input/event'+str(i+3)) for i in range(len(names))]
        mapping={str(p/'device/name'):n for p,n in zip(entries,names)}
        mapping['/sys/class/graphics/fb0/dev']=framebuffer_dev
        def metadata(path):
            source=str(path);minor={'/dev/fb0':0,'/dev/tty0':0,'/dev/tty8':8,'/dev/input/event3':67}.get(source,68)
            major=29 if source=='/dev/fb0' else (13 if source.startswith('/dev/input/') else 4)
            return SimpleNamespace(st_mode=node_mode,st_uid=owner,st_rdev=os.makedev(major,minor+int(wrong_device)))
        from contextlib import ExitStack
        stack=ExitStack();stack.enter_context(patch.object(display.os,'readlink',return_value=display.FRAMEBUFFER_SYSFS_LINK if framebuffer_link is None else framebuffer_link));stack.enter_context(patch.object(display.Path,'glob',return_value=entries))
        stack.enter_context(patch.object(display.Path,'is_file',return_value=True))
        stack.enter_context(patch.object(display.Path,'read_text',lambda p:mapping[str(p)]))
        stack.enter_context(patch.object(display.Path,'lstat',metadata));return stack
    def test_only_one_known_touchscreen_and_exact_root_owned_character_nodes(self):
        with self.hardware():self.assertEqual(display.hardware_nodes()['/dev/input/portal-touch'],'/dev/input/event3')
        for values in [{'names':()},{'names':('unknown',)},{'names':('gt9xxnew_ts','gt9xxnew_ts')},
                       {'framebuffer_link':'../../devices/pci0000:00/fb0'},{'framebuffer_dev':'29:1'},
                       {'owner':1000},{'node_mode':stat.S_IFCHR|0o666},{'node_mode':stat.S_IFREG|0o660},{'wrong_device':True}]:
            with self.subTest(values=values),self.hardware(**values),self.assertRaises(ValueError):display.hardware_nodes()

if __name__=='__main__':unittest.main()
