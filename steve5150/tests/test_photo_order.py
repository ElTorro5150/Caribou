import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from steve5150 import frameos_control as control
import test_app as fixtures

class PhotoOrderTests(unittest.TestCase):
    setUp=fixtures.Steve5150AppTests.setUp
    tearDown=fixtures.Steve5150AppTests.tearDown
    authenticate_test_client=fixtures.Steve5150AppTests.authenticate_test_client
    origin_headers=fixtures.Steve5150AppTests.origin_headers
    def test_auth_origin_and_value_guard_order_changes(self):
        with patch("steve5150.app.set_slideshow_order") as setter:
            self.assertEqual(self.client.post("/api/slideshow/order",json={"imageOrder":"random"},headers=self.origin_headers()).status_code,401)
            self.authenticate_test_client()
            self.assertEqual(self.client.post("/api/slideshow/order",json={"imageOrder":"random"}).status_code,403)
            for value in [None,[],"unsupported",True]:
                self.assertEqual(self.client.post("/api/slideshow/order",json={"imageOrder":value},headers=self.origin_headers()).status_code,400)
            setter.assert_not_called()
    def test_valid_order_is_confirmed_and_returns_unchanged_interval(self):
        self.authenticate_test_client()
        with patch("steve5150.app.set_slideshow_order",return_value={"imageOrder":"alphabetical","slideshowInterval":30}) as setter:
            result=self.client.post("/api/slideshow/order",json={"imageOrder":"alphabetical"},headers=self.origin_headers())
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json["intervalSeconds"],30)
            self.assertEqual(result.json["imageOrder"],"alphabetical")
            self.assertEqual(setter.call_args.args[1],"alphabetical")
    def test_order_update_only_sends_order_and_hold(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"frame.json";path.write_text('{"frameAccessKey":"test-key"}')
            with patch("steve5150.frameos_control.get_frameos_status",side_effect=[{"slideshowInterval":30,"imageOrder":"random"},{"sceneId":control.SLIDESHOW_ID,"imageOrder":"alphabetical","slideshowInterval":30}]),patch("steve5150.frameos_control._json_request") as request:
                result=control.set_slideshow_order(path,"alphabetical")
            self.assertEqual(request.call_args.kwargs["payload"]["state"],{"imageOrder":"alphabetical","navCommand":"hold"})
            self.assertEqual(result["slideshowInterval"],30)
    def test_failed_confirmation_reports_error(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"frame.json";path.write_text('{"frameAccessKey":"test-key"}')
            with patch("steve5150.frameos_control.get_frameos_status",return_value={"slideshowInterval":30,"imageOrder":"random"}),patch("steve5150.frameos_control._json_request"),patch("steve5150.frameos_control.time.monotonic",side_effect=[0,0,4]),patch("steve5150.frameos_control.time.sleep"):
                with self.assertRaises(control.FrameOSControlError):control.set_slideshow_order(path,"alphabetical")
