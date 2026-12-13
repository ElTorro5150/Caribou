import os,time,unittest
@unittest.skipUnless(os.name=='posix' and bool(os.environ.get('DISPLAY')),'Isolated GTK display required')
class DialogTests(unittest.TestCase):
    def test_explicit_shortcut_starts_once_and_unknown_status_never_starts(self):
        import gi
        gi.require_version('Gtk','3.0')
        from gi.repository import Gtk
        from ui import UploadDialog
        for initial,expected in [('idle',['status','start']),('unknown',['status']),('active',['status'])]:
            calls=[]
            active={'state':'active','password':'SyntheticPhonePassword24','remainingSeconds':200}
            def transport(action):
                calls.append(action)
                return active if action=='start' or initial=='active' else {'state':initial}
            parent=Gtk.Window();dialog=UploadDialog(parent,lambda *_:None,lambda:None,transport=transport,autostart=True)
            try:
                end=time.monotonic()+3
                while (dialog.busy or len(calls)<len(expected)) and time.monotonic()<end:
                    while Gtk.events_pending():Gtk.main_iteration_do(False)
                    time.sleep(.01)
                self.assertEqual(calls,expected);self.assertFalse(dialog.start_once)
            finally:dialog.dialog.destroy();parent.destroy()
    def test_background_poll_keeps_ready_buttons_steady(self):
        import threading
        import gi
        gi.require_version('Gtk','3.0')
        from gi.repository import Gtk
        from ui import UploadDialog
        for value in ({'state':'idle'},{'state':'active','password':'SyntheticPhonePassword24','remainingSeconds':200}):
            entered=threading.Event();release=threading.Event();block=[False]
            def transport(action):
                if block[0]:entered.set();release.wait(2)
                return value
            parent=Gtk.Window();dialog=UploadDialog(parent,lambda *_:None,lambda:None,transport=transport)
            def pump():
                end=time.monotonic()+3
                while dialog.busy and time.monotonic()<end:
                    while Gtk.events_pending():Gtk.main_iteration_do(False)
                    time.sleep(.01)
                self.assertFalse(dialog.busy)
            try:
                pump();expected=(dialog.start.get_sensitive(),dialog.stop.get_sensitive())
                self.assertIn(True,expected)
                block[0]=True;dialog.fetch('status');self.assertTrue(entered.wait(1))
                self.assertEqual((dialog.start.get_sensitive(),dialog.stop.get_sensitive()),expected)
                release.set();pump()
                self.assertEqual((dialog.start.get_sensitive(),dialog.stop.get_sensitive()),expected)
            finally:release.set();dialog.dialog.destroy();parent.destroy()

    def test_qr_black_and_white_stay_opaque_across_countdown_redraws(self):
        import ctypes as c
        import gi
        gi.require_version('Gtk','3.0');gi.require_version('GdkX11','3.0')
        from gi.repository import Gtk,GdkX11
        from ui import UploadDialog
        parent=Gtk.Window()
        value={'state':'active','password':'SyntheticPhonePassword24','remainingSeconds':200}
        dialog=UploadDialog(parent,lambda *_:None,lambda:None,transport=lambda _:value)
        lib=c.CDLL('libX11.so.6');P=c.c_void_p;W=c.c_ulong
        lib.XOpenDisplay.argtypes=[c.c_char_p];lib.XOpenDisplay.restype=P
        lib.XGetImage.argtypes=[P,W,c.c_int,c.c_int,c.c_uint,c.c_uint,W,c.c_int];lib.XGetImage.restype=P
        lib.XGetPixel.argtypes=[P,c.c_int,c.c_int];lib.XGetPixel.restype=W
        lib.XDestroyImage.argtypes=[P];lib.XCloseDisplay.argtypes=[P]
        display=lib.XOpenDisplay(None);self.assertTrue(display)
        try:
            end=time.monotonic()+3
            while dialog.busy and time.monotonic()<end:
                while Gtk.events_pending():Gtk.main_iteration_do(False)
                time.sleep(.01)
            self.assertIsNotNone(dialog.card)
            card=dialog.card;side=(len(card.matrix)+8)*6
            for remaining in (200,199,198):
                dialog.render({**value,'remainingSeconds':remaining})
                while Gtk.events_pending():Gtk.main_iteration_do(False)
                dialog.dialog.get_display().sync()
                self.assertEqual(dialog.dialog.get_position(),(0,0))
                self.assertEqual(dialog.dialog.get_size(),(1024,600))
                mx,my=dialog.mark.translate_coordinates(dialog.dialog,0,0)
                allocation=dialog.mark.get_allocation()
                self.assertGreaterEqual(mx,0);self.assertGreaterEqual(my,0)
                self.assertLessEqual(mx+allocation.width,1024)
                self.assertLessEqual(my+allocation.height,dialog.message.translate_coordinates(dialog.dialog,0,0)[1])
                self.assertIs(dialog.card,card)
                x,y=card.code.translate_coordinates(dialog.dialog,0,0)
                xid=GdkX11.X11Window.get_xid(dialog.dialog.get_window())
                image=lib.XGetImage(display,xid,x,y,side,side,W(-1).value,2)
                self.assertTrue(image)
                try:
                    for row in range(len(card.matrix)+8):
                        for column in range(len(card.matrix)+8):
                            pixel=int(lib.XGetPixel(image,column*6+3,row*6+3))
                            dark=4<=row<len(card.matrix)+4 and 4<=column<len(card.matrix)+4 and card.matrix[row-4][column-4]
                            self.assertEqual(pixel,0xff000000 if dark else 0xffffffff)
                finally:lib.XDestroyImage(image)
        finally:
            lib.XCloseDisplay(display);dialog.dialog.destroy();parent.destroy()

    def test_start_ready_stop_and_slideshow_actions_use_fixed_transport(self):
        import gi
        gi.require_version('Gtk','3.0')
        from gi.repository import Gtk
        from ui import UploadDialog
        events=[];states=[];done=[]
        active={'state':'active','password':'SyntheticPhonePassword24','remainingSeconds':200}
        def transport(action):
            events.append(action)
            return {'status':{'state':'idle'},'start':active,'stop':{'state':'stopped'}}[action]
        parent=Gtk.Window();dialog=UploadDialog(parent,states.append,lambda:done.append(True),transport=transport)
        def pump():
            end=time.monotonic()+2
            while time.monotonic()<end:
                while Gtk.events_pending():Gtk.main_iteration_do(False)
                if not dialog.busy:return
                time.sleep(.01)
            self.fail('Isolated UI operation timed out')
        try:
            self.assertEqual(dialog.dialog.get_visual().get_depth(),32)
            pump();self.assertEqual(events,['status']);self.assertTrue(dialog.start.get_sensitive())
            dialog.dialog.response(101);pump();self.assertEqual(events[-1],'start');self.assertIsNotNone(dialog.card)
            self.assertFalse(dialog.start.get_sensitive());self.assertTrue(dialog.stop.get_sensitive())
            dialog.dialog.response(102);pump();self.assertEqual(events[-1],'stop');self.assertIsNone(dialog.card)
            dialog.dialog.response(103);self.assertEqual(done,[True]);self.assertTrue(dialog.closed)
        finally:dialog.dialog.destroy();parent.destroy()
    def test_dismissal_clears_card_without_stopping_bounded_upload(self):
        import gi
        gi.require_version('Gtk','3.0')
        from gi.repository import Gtk
        from ui import UploadDialog
        events=[]
        parent=Gtk.Window()
        def transport(action):events.append(action);return {'state':'active','password':'SyntheticPhonePassword24','remainingSeconds':30}
        dialog=UploadDialog(parent,lambda *_:None,lambda:None,transport=transport)
        end=time.monotonic()+2
        while dialog.busy and time.monotonic()<end:
            while Gtk.events_pending():Gtk.main_iteration_do(False)
            time.sleep(.01)
        self.assertIsNotNone(dialog.card)
        dialog.dialog.destroy();parent.destroy()
        self.assertTrue(dialog.closed);self.assertIsNone(dialog.password);self.assertIsNone(dialog.card)
        self.assertNotIn('stop',events)
if __name__=='__main__':unittest.main()
