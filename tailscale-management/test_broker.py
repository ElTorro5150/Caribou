"""Protocol admission with synthetic effects only; no daemon or account."""
import contextlib
import json
import unittest
from broker import handle,unique


class IO:
    def __init__(self):self.locked=False;self.busy=False
    @contextlib.contextmanager
    def operation(self):
        if self.busy:raise ValueError('backup busy')
        self.locked=True
        try:yield
        finally:self.locked=False


class Controller:
    def __init__(self):self.io=IO();self.calls=[]
    def status(self,owner=False):self.calls.append(('status',owner));return {'state':'paused'}
    def perform(self,value):
        if not self.io.locked:raise AssertionError('mutation without backup lock')
        self.calls.append(('perform',value));return {'state':'paused'}


class ProtocolTests(unittest.TestCase):
    def setUp(self):self.c=Controller()
    def test_public_probe_never_requests_owner_secrets(self):
        handle({'probe':True},self.c);self.assertEqual(self.c.calls,[('status',False)])
    def test_owner_status_requires_literal_scope(self):
        handle({'ownerStatus':True},self.c);self.assertEqual(self.c.calls,[('status',True)])
    def test_duplicate_scope_or_action_refused(self):
        for text in ('{"ownerStatus":true,"ownerStatus":false}','{"action":"enable-web","action":"sign-out"}'):
            with self.assertRaises(ValueError):json.loads(text,object_pairs_hook=unique)
    def test_mutations_hold_backup_lock_until_effects_finish(self):
        handle({'action':'synthetic'},self.c);self.assertEqual(self.c.calls[0][0],'perform');self.assertFalse(self.c.io.locked)
    def test_busy_backup_refuses_mutation_without_effect(self):
        self.c.io.busy=True
        with self.assertRaises(ValueError):handle({'action':'synthetic'},self.c)
        self.assertEqual(self.c.calls,[])
    def test_readonly_status_remains_available_during_backup(self):
        self.c.io.busy=True;self.assertTrue(handle({'probe':True},self.c)['ok'])


if __name__=='__main__':unittest.main()
