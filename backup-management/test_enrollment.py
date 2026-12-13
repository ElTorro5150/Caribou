import hashlib,json,unittest
from enrollment import render

class EnrollmentTests(unittest.TestCase):
    def test_only_explicit_uuid_has_bounded_noexec_mount_and_local_nightly_time(self):
        value=render("12345678-abcd-abcd-abcd-123456789abc",112742891520,123731968000,"America/Chicago")
        record=json.loads(value["enrollment"])
        self.assertEqual(record["mountUnitSha256"],hashlib.sha256(value["mount"]).hexdigest())
        self.assertIn(b"Options=rw,nodev,nosuid,noexec",value["mount"])
        self.assertIn(b"JobRunningTimeoutSec=45s",value["mount"])
        self.assertIn(b"TimeoutSec=30s",value["mount"])
        self.assertNotIn(b"WantedBy",value["mount"])
        self.assertIn(b"03:15:00 America/Chicago",value["timer"])
        self.assertNotIn("timezone",record)
    def test_injection_boolean_sizes_unknown_timezone_and_internal_shape_refused(self):
        uuid="12345678-abcd-abcd-abcd-123456789abc"
        for args in ((uuid+"\nOptions=exec",10,20,"UTC"),(uuid,True,20,"UTC"),
                     (uuid,20,20,"UTC"),(uuid,10,20,"UTC\nUnit=evil.service"),
                     ("12345678-abcd-abcd-abcd-123456789abc",10,20,"Unknown/NoZone")):
            with self.subTest(args=args),self.assertRaises((ValueError,KeyError)):render(*args)

if __name__=="__main__":unittest.main()
