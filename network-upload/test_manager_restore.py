import unittest
from manager import Manager,NM,ROOT
DEVICE=ROOT+'/Devices/2'
ACTIVE=ROOT+'/ActiveConnection/4'
ORIGINAL=ROOT+'/Settings/1'
CHECKPOINT=ROOT+'/Checkpoint/1'
class ActualRollbackSemantics(Manager):
    def __init__(self,exists=True,result=0):self.owner=':1.2';self.exists=exists;self.result=result;self.calls=[]
    def get(self,path,interface,name):
        if (path,name)==(ROOT,'Checkpoints'):return [CHECKPOINT] if self.exists else []
        if (path,name)==(DEVICE,'State'):return 100
        if (path,name)==(DEVICE,'ActiveConnection'):return ACTIVE
        if (path,name)==(ACTIVE,'Connection'):return ORIGINAL
        raise AssertionError('Unexpected metadata read')
    def method(self,name,signature,values):
        self.calls.append(name)
        if name=='CheckpointRollback':
            self.exists=False
            return ({DEVICE:self.result},)
        raise AssertionError('Already-consumed checkpoint must not be destroyed again')
class RestoreTests(unittest.TestCase):
    def lease(self):return {'owner':':1.2','device':DEVICE,'original':ORIGINAL,'checkpoint':CHECKPOINT}
    def test_native_rollback_consumes_checkpoint_without_second_destroy(self):
        m=ActualRollbackSemantics();m.restore(self.lease())
        self.assertEqual(m.calls,['CheckpointRollback'])
    def test_recovery_after_rollback_is_read_only_and_idempotent(self):
        m=ActualRollbackSemantics(False);m.restore(self.lease());self.assertEqual(m.calls,[])
    def test_failed_device_rollback_not_reported_as_success(self):
        with self.assertRaisesRegex(ValueError,'wifi-rollback-needs-review'):ActualRollbackSemantics(result=3).restore(self.lease())
    def test_restarted_daemon_refused_before_mutation(self):
        m=ActualRollbackSemantics();lease=self.lease();lease['owner']=':1.99'
        with self.assertRaisesRegex(ValueError,'manager-restarted'):m.restore(lease)
        self.assertEqual(m.calls,[])
if __name__=='__main__':unittest.main()
