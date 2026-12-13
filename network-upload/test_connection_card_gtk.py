"""Synthetic UI test under an isolated Xvfb display; never physical Steve UI."""
import os,unittest
@unittest.skipUnless(os.name=='posix' and bool(os.environ.get('DISPLAY')),'Isolated GTK display required')
class CardDisplayTests(unittest.TestCase):
    def test_pixels_stop_action_and_private_card_clear(self):
        import gi
        gi.require_version('Gtk','3.0')
        from gi.repository import Gtk
        from connection_card import ConnectionCard
        if not Gtk.init_check()[0]:self.skipTest('GTK display unavailable')
        calls=[];card=ConnectionCard('SyntheticPhonePassword24',lambda:calls.append('stop'))
        window=Gtk.Window();window.set_default_size(1024,600);window.add(card.widget)
        try:
            window.show_all()
            while Gtk.events_pending():Gtk.main_iteration_do(False)
            from gi.repository import Gdk
            size=len(card.matrix);side=(size+8)*6
            position=card.code.translate_coordinates(window,0,0)
            pixbuf=Gdk.pixbuf_get_from_window(window.get_window(),position[0],position[1],side,side)
            self.assertIsNotNone(pixbuf)
            self.assertEqual(pixbuf.get_width(),side);self.assertEqual(pixbuf.get_height(),side)
            pixels=pixbuf.get_pixels();stride=pixbuf.get_rowstride();channels=pixbuf.get_n_channels()
            for y in range(side):
                for x in range(side):
                    mx=x//6-4;my=y//6-4
                    dark=0<=mx<size and 0<=my<size and card.matrix[my][mx]
                    offset=y*stride+x*channels
                    self.assertEqual(pixels[offset:offset+3],b'\0'*3 if dark else b'\xff'*3)
            def labels(widget):
                if isinstance(widget,Gtk.Label):return [widget.get_text()]
                return [text for child in getattr(widget,'get_children',lambda:[])() for text in labels(child)]
            self.assertNotIn('SyntheticPhonePassword24',' '.join(labels(card.widget)))
            card.clear();self.assertEqual(card.matrix,());self.assertFalse(card.code.get_visible())
            self.assertEqual(card.canvas.get_children(),[])
        finally:window.destroy()
if __name__=='__main__':unittest.main()
