import unittest
from model import settings,dnsmasq_arguments,check_routes
class Variant:
    def __init__(self,signature,value):self.signature,self.value=signature,value
class ModelTests(unittest.TestCase):
    def test_protected_volatile_ready_profile_has_no_sharing_or_autoactivation(self):
        s=settings(Variant,'SyntheticPublicPassword42')
        self.assertEqual(s['802-11-wireless']['mode'].value,'ap')
        self.assertEqual(s['802-11-wireless-security']['key-mgmt'].value,'wpa-psk')
        self.assertEqual(s['802-11-wireless-security']['proto'].value,['rsn'])
        self.assertEqual(s['802-11-wireless-security']['pairwise'].value,['ccmp'])
        self.assertEqual(s['802-11-wireless-security']['group'].value,['ccmp'])
        self.assertFalse(s['connection']['autoconnect'].value)
        self.assertEqual(s['ipv4']['method'].value,'manual')
        self.assertTrue(s['ipv4']['never-default'].value)
        self.assertEqual(s['ipv6']['method'].value,'disabled')
    def test_unsafe_or_weak_passwords_refused(self):
        for value in ('', 'short', 'abcdefghijklmno\n', 'A'*64, 'é'*20):
            with self.assertRaises(ValueError):settings(Variant,value)
    def test_dhcp_only_local_dns_no_gateway_no_upstream_or_leases(self):
        args=dnsmasq_arguments()
        for value in ('--no-resolv','--no-hosts','--dhcp-option=3','--leasefile-ro','--except-interface=lo','--bind-interfaces','--conf-file=/dev/null'):
            self.assertIn(value,args)
        self.assertFalse(any(a.startswith(('--server=','--dhcp-script=','--enable-tftp')) for a in args))
        self.assertIn('--listen-address=10.203.0.1',args)
        self.assertIn('--interface=wlan0',args)
    def test_existing_specific_subnet_conflict_refused(self):
        for destination in ('10.203.0.0/24','10.0.0.0/8','10.203.0.7/32'):
            with self.assertRaises(ValueError):check_routes([{'dst':destination}])
        check_routes([{'dst':'default'},{'dst':'192.168.123.0/24'}])
if __name__=='__main__':unittest.main()
