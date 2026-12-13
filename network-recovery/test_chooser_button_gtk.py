"""Real GTK controls, fake network backends; never scan or switch a network."""
import os,runpy,sys,unittest
from pathlib import Path
from types import SimpleNamespace,ModuleType
from unittest.mock import Mock,patch

@unittest.skipUnless(os.name=='posix' and bool(os.environ.get('DISPLAY')),'Isolated GTK display required')
class ChooserButtonTests(unittest.TestCase):
    def test_cancel_is_for_pending_connection_only_and_done_explains_exit(self):
        self.check_mode(False)

    def test_portal_cancel_obeys_the_same_pending_change_and_upload_guards(self):
        self.check_mode(True)

    def test_main_menu_shortcut_opens_the_upload_page_with_explicit_autostart(self):
        self.check_mode(True,True)

    def check_mode(self,portal_mode,direct=False):
        import gi
        gi.require_version('Gtk','3.0')
        from gi.repository import Gtk,GLib
        modules={}
        for name,values in {
            'network_transaction':{'NetworkAttempt':Mock(side_effect=AssertionError('No backend construction')),'validate_password':Mock()},
            'recovery_network':{'GioNetworkManager':Mock(side_effect=AssertionError('No network access'))},
            'reset_client':{'ready':lambda:False,'request':Mock(side_effect=AssertionError('No reset'))},
            'client':{'request':Mock(side_effect=AssertionError('No upload controller access'))},
            'stable_manager':{'StableManager':Mock(side_effect=AssertionError('No network access'))},
            'native_controller':{'NativeController':Mock(side_effect=AssertionError('No portal operation')),'HANDOFF_EXIT':42},
            'idle_timer':{'IdleTimer':lambda *a,**k:SimpleNamespace(touch=lambda:None,expired=lambda:False)},
            'ui':{'UploadDialog':Mock(),'BLOCKING':{'starting','active','stopping','unknown'}}}.items():
            module=ModuleType(name);module.__dict__.update(values);modules[name]=module
        # Pending timers/idle callbacks are deliberately not run: no inventory,
        # controller request, GLib main loop or physical display is involved.
        argv=['chooser.py','--enable-connections']
        if portal_mode:argv+=['--portal-session-directory','/run/public-synthetic-portal']
        if direct:argv+=['--start-upload']
        with patch.dict(sys.modules,modules),patch.object(sys,'argv',argv),\
             patch.object(os,'geteuid',return_value=0),patch.object(Gtk,'main'),patch.object(Gtk,'main_quit'),\
             patch.object(GLib,'idle_add',return_value=1) as idle,patch.object(GLib,'timeout_add_seconds',return_value=2):
            ns=runpy.run_path(str(Path(__file__).with_name('chooser.py')),run_name='chooser_fixture')
            g=ns['cancel'].__globals__;window=g['window']
            try:
                cancel=g['cancel_button']
                self.assertEqual(cancel.get_label(),'Cancel connection');self.assertFalse(cancel.get_sensitive())
                g['upload']['blocked']=False  # synthetic status poll completed idle
                g['work']=Mock(side_effect=AssertionError('No operation without a checkpoint'))
                g['cancel']();g['work'].assert_not_called()
                self.assertIn('Done',g['message'].get_text())
                g['attempt']=SimpleNamespace(checkpoint='synthetic-pending-change')
                g['upload']['blocked']=False;g['refresh_cancel_button']();self.assertTrue(cancel.get_sensitive())
                for state in ('busy','upload','closing'):
                    g['busy']['value']=state=='busy';g['upload']['blocked']=state=='upload';g['closing']['value']=state=='closing'
                    g['refresh_cancel_button']();self.assertFalse(cancel.get_sensitive())
                g['busy']['value']=g['upload']['blocked']=g['closing']['value']=False
                g['attempt'].checkpoint=None;g['refresh_cancel_button']();self.assertFalse(cancel.get_sensitive())
                done=next(b for b in g['controls'].get_children() if b.get_label()=='Done')
                self.assertIn('slideshow',done.get_tooltip_text())
                if direct:
                    g['upload']['available']=True;g['UploadDialog']=modules['ui'].UploadDialog
                    callback=next(c.args[0] for c in idle.call_args_list if 'open_upload' in getattr(c.args[0],'__code__',SimpleNamespace(co_names=())).co_names)
                    callback()
                    g['UploadDialog'].assert_called_once_with(window,g['upload_state'],g['done'],autostart=True)
                for name in ('network_transaction','recovery_network','reset_client','client'):
                    for value in modules[name].__dict__.values():
                        if isinstance(value,Mock):value.assert_not_called()
            finally:window.destroy()

if __name__=='__main__':unittest.main()
