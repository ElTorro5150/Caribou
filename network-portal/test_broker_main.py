import os,socket,stat,unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch
import broker_main as broker

class BrokerAdmissionTests(unittest.TestCase):
    def context(self,*,uid=995,groups=(995,),capabilities=1<<13,nnp=1,socket_path=None,socket_owner=0,socket_mode=stat.S_IFSOCK|0o600):
        stack=ExitStack()
        def user(name):
            number=995 if name=='steve-portal-broker' else 994
            return SimpleNamespace(pw_name=name,pw_uid=number,pw_gid=number,pw_shell='/usr/sbin/nologin',pw_dir='/nonexistent')
        self.listener=SimpleNamespace(family=socket.AF_UNIX,type=socket.SOCK_STREAM,
            getsockname=lambda:socket_path or broker.CONTROL,getsockopt=lambda *args:1)
        for name,value in [('getuid',uid),('getgid',995),('getgroups',list(groups)),('getpid',234)]:
            stack.enter_context(patch.object(broker.os,name,return_value=value))
        stack.enter_context(patch.object(broker.os,'getgrouplist',side_effect=lambda name,gid:[gid]))
        stack.enter_context(patch.object(broker.pwd,'getpwnam',side_effect=user))
        stack.enter_context(patch.object(broker.Path,'read_text',return_value='CapEff:\t'+hex(capabilities)[2:]+'\n'))
        stack.enter_context(patch.object(broker.ctypes,'CDLL',return_value=SimpleNamespace(prctl=lambda *args:nnp)))
        stack.enter_context(patch.dict(broker.os.environ,{'LISTEN_PID':'234','LISTEN_FDS':'1','LISTEN_FDNAMES':'control'},clear=True))
        stack.enter_context(patch.object(broker.socket,'socket',return_value=self.listener))
        stack.enter_context(patch.object(broker.Path,'lstat',return_value=SimpleNamespace(st_mode=socket_mode,st_uid=socket_owner)))
        return stack
    def test_dedicated_role_single_capability_nnp_and_root_owned_control_fd(self):
        with self.context():
            listener,browser=broker.admit();self.assertIs(listener,self.listener);self.assertEqual(browser,994)
    def test_root_owner_extra_group_or_any_other_capability_refused(self):
        for values in [{'uid':0},{'uid':1000},{'groups':(995,27)},{'capabilities':0},{'capabilities':(1<<13)|(1<<21)}]:
            with self.subTest(values=values),self.context(**values),self.assertRaises(ValueError):broker.admit()
    def test_unset_privilege_flag_or_arbitrary_control_socket_refused(self):
        for values in [{'nnp':0},{'socket_path':'/run/systemd/private'},{'socket_owner':1000},
                       {'socket_mode':stat.S_IFSOCK|0o666},{'socket_mode':stat.S_IFREG|0o600}]:
            with self.subTest(values=values),self.context(**values),self.assertRaises(ValueError):broker.admit()
    def test_missing_socket_activation_or_an_extra_fd_refused(self):
        for name,value in [('LISTEN_PID','235'),('LISTEN_FDS','2'),('LISTEN_FDNAMES','untrusted')]:
            with self.context(),patch.dict(broker.os.environ,{name:value}),self.assertRaises(ValueError):broker.admit()

if __name__=='__main__':unittest.main()
