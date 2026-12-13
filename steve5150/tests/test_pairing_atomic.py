import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch
from steve5150 import db


class AtomicEnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'synthetic.sqlite3'
        db.init_db(self.path)
        self.token, self.expires = db.open_pairing(self.path, 120)

    def tearDown(self):
        self.tmp.cleanup()

    def enroll(self, name, token=None):
        return db.enroll_credential(self.path, pairing_token=self.token if token is None else token,
            credential_id=name, public_key=b'synthetic-not-a-real-key', sign_count=0,
            transports=['internal'], device_name='Synthetic phone', aaguid=None, backed_up=False)

    def test_two_prevalidated_contenders_save_exactly_one_passkey(self):
        barrier = Barrier(2)
        def contender(name):
            self.assertTrue(db.validate_pairing_token(self.path, self.token))
            barrier.wait(timeout=5)
            return self.enroll(name)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(contender, ('one', 'two')))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(len(db.active_credentials(self.path)), 1)
        self.assertFalse(db.validate_pairing_token(self.path, self.token))

    def test_expiry_after_initial_validation_does_not_save_passkey(self):
        self.assertTrue(db.validate_pairing_token(self.path, self.token))
        with patch.object(db, 'now', return_value=self.expires):
            self.assertFalse(self.enroll('expired'))
        self.assertEqual(db.active_credentials(self.path), [])

    def test_replaced_invitation_and_invalid_token_leave_no_passkey(self):
        db.open_pairing(self.path, 120)
        self.assertFalse(self.enroll('replaced'))
        self.assertFalse(self.enroll('wrong', 'invalid-token'))
        self.assertFalse(self.enroll('empty', ''))
        self.assertEqual(db.active_credentials(self.path), [])

    def test_failed_insert_rolls_back_invitation_consumption(self):
        with self.assertRaises(sqlite3.IntegrityError):
            db.enroll_credential(self.path, pairing_token=self.token, credential_id='bad',
                public_key=None, sign_count=0, transports=[], device_name='Synthetic',
                aaguid=None, backed_up=False)
        self.assertTrue(db.validate_pairing_token(self.path, self.token))
        self.assertEqual(db.active_credentials(self.path), [])
        self.assertTrue(self.enroll('retry'))

    def test_successful_invitation_cannot_be_reused(self):
        self.assertTrue(self.enroll('first'))
        self.assertFalse(self.enroll('second'))
        self.assertEqual(len(db.active_credentials(self.path)), 1)
