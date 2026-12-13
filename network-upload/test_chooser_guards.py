"""Exercise production chooser functions without loading GTK or a live manager."""
import ast,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
SOURCE=Path(__file__).resolve().parents[1]/'network-recovery'/'chooser.py'
@unittest.skipUnless(SOURCE.is_file(),'Production chooser source required')
class ChooserGuards(unittest.TestCase):
    def function(self,name,namespace):
        tree=ast.parse(SOURCE.read_text(encoding='utf-8'))
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(SOURCE),'exec'),namespace)
        return namespace[name]
    def test_upload_mode_refuses_all_other_network_mutations_before_work(self):
        for name in ('select','refresh','connect','keep','cancel','check_connection','sign_in'):
            namespace={'upload':{'blocked':True},'message':Mock()}
            function=self.function(name,namespace)
            function({}) if name=='select' else function()
            namespace['message'].set_text.assert_called_once()
    def test_reset_remains_available_when_upload_control_is_unavailable(self):
        client=SimpleNamespace(ready=Mock(return_value=False))
        namespace={'upload':{'state':'unknown'},'busy':{'value':False},'args':SimpleNamespace(enable_connections=True),'reset_client':client,'message':Mock()}
        self.function('reset_network',namespace)();client.ready.assert_called_once()
    def test_done_returns_to_photos_without_stopping_independent_upload(self):
        attempt=SimpleNamespace(cancel=Mock());window=Mock()
        namespace={'upload':{'blocked':True},'busy':{'value':False},'portal':None,'attempt':attempt,'window':window}
        namespace['work']=lambda task,finished:(task(),finished(None,False))
        self.function('done',namespace)();attempt.cancel.assert_called_once();window.destroy.assert_called_once()
    def test_pending_network_attempt_refuses_upload_dialog(self):
        dialog=Mock();namespace={'busy':{'value':False},'args':SimpleNamespace(enable_connections=True),
          'upload':{'available':True},'attempt':SimpleNamespace(checkpoint='pending'), 'message':Mock(),'UploadDialog':dialog}
        self.function('open_upload',namespace)();dialog.assert_not_called()
if __name__=='__main__':unittest.main()
