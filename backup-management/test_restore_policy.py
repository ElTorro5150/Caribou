import base64
import unittest
from restore_policy import merge_credentials, settings


def row(ident='device1', counter=10, revoked=None, key=b'public-synthetic-key'):
    return {'credential_id':ident,'public_key':base64.b64encode(key).decode(),'sign_count':counter,
            'transports_json':'["internal"]','device_name':'Synthetic phone','aaguid':None,
            'backed_up':0,'created_at':1,'last_used_at':2,'revoked_at':revoked}


class PolicyTests(unittest.TestCase):
    def test_restoring_old_backup_cannot_reduce_counter_or_unrevoke_live_device(self):
        result = merge_credentials([row(counter=90, revoked=50)], [row(counter=2)])
        self.assertEqual(result[0]['sign_count'],90)
        self.assertEqual(result[0]['revoked_at'],50)

    def test_saved_revocation_and_newer_counter_remain_effective(self):
        result = merge_credentials([row(counter=2)], [row(counter=90,revoked=50)])
        self.assertEqual(result[0]['sign_count'],90)
        self.assertEqual(result[0]['revoked_at'],50)

    def test_devices_enrolled_after_backup_are_retained(self):
        result=merge_credentials([row('new')],[row('old')])
        self.assertEqual([r['credential_id'] for r in result],['new','old'])

    def test_key_conflict_duplicate_and_combined_limit_refused(self):
        for current,saved in [([row(key=b'other')],[row()]),([row(),row()],[]),
                ([row('a'+str(i)) for i in range(80)],[row('b'+str(i)) for i in range(80)])]:
            with self.assertRaises(ValueError):merge_credentials(current,saved)

    def test_settings_validate_timezone_toggles_and_presets(self):
        result=settings('display_schedule.json',b'{"enabled":true,"timezone":"America/Chicago","wakeTime":"05:30","sleepTime":"19:30"}')
        self.assertEqual(result['timezone'],'America/Chicago')
        self.assertEqual(settings('slideshow.json',b'{"interval":30}'),{'interval':30})
        for name,value in [('display_schedule.json',b'{"timezone":"../../etc"}'),
                ('display_schedule.json',b'{"command":"run"}'),('slideshow.json',b'{"interval":31}'),
                ('startup_splash.json',b'{"enabled":1}'),('slideshow.json',b'{"interval":30,"interval":60}')]:
            with self.assertRaises(ValueError):settings(name,value)


if __name__ == '__main__':unittest.main()
