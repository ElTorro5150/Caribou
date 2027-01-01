from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from steve5150 import frameos_control as control


class FrameOSControlTests(unittest.TestCase):
    def frame_json(self, root: Path) -> Path:
        path = root / "frame.json"
        path.write_text(json.dumps({"frameAccessKey": "test-key"}))
        return path

    def test_status_reads_slideshow_state_without_exposing_key(self):
        with tempfile.TemporaryDirectory() as td:
            frame_json = self.frame_json(Path(td))
            with patch(
                "steve5150.frameos_control._json_request",
                return_value={
                    "sceneId": control.SLIDESHOW_ID,
                    "states": {
                        control.SLIDESHOW_ID: {
                            "cycleSeconds": 15,
                            "fadeSeconds": -1,
                        }
                    },
                },
            ) as request:
                result = control.get_frameos_status(frame_json)
            self.assertEqual(result["sceneName"], "Slideshow")
            self.assertEqual(result["slideshowInterval"], 15)
            self.assertFalse(result["fadeEnabled"])
            args = request.call_args.args
            self.assertEqual(args[1], "test-key")

    def test_unknown_interval_is_reported_as_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            frame_json = self.frame_json(Path(td))
            with patch(
                "steve5150.frameos_control._json_request",
                return_value={
                    "sceneId": control.SLIDESHOW_ID,
                    "states": {
                        control.SLIDESHOW_ID: {
                            "cycleSeconds": 17,
                            "fadeSeconds": 0,
                        }
                    },
                },
            ):
                result = control.get_frameos_status(frame_json)
            self.assertIsNone(result["slideshowInterval"])

    def test_set_interval_rejects_values_outside_presets(self):
        with tempfile.TemporaryDirectory() as td:
            frame_json = self.frame_json(Path(td))
            with self.assertRaises(ValueError):
                control.set_slideshow_interval(frame_json, 17)

    def test_set_interval_forces_no_fade_and_confirms_state(self):
        with tempfile.TemporaryDirectory() as td:
            frame_json = self.frame_json(Path(td))
            with patch(
                "steve5150.frameos_control._json_request",
                return_value={},
            ) as request, patch(
                "steve5150.frameos_control.get_frameos_status",
                return_value={
                    "sceneId": control.SLIDESHOW_ID,
                    "sceneName": "Slideshow",
                    "slideshowInterval": 30,
                    "refreshInterval": 30,
                    "fadeEnabled": False,
                },
            ):
                result = control.set_slideshow_interval(frame_json, 30)

            self.assertEqual(result["slideshowInterval"], 30)
            _, kwargs = request.call_args
            payload = kwargs["payload"]
            self.assertEqual(payload["sceneId"], control.SLIDESHOW_ID)
            self.assertEqual(payload["state"]["cycleSeconds"], 30)
            self.assertEqual(payload["state"]["refreshInterval"], 30)
            self.assertEqual(payload["state"]["fadeSeconds"], -1)

    def test_missing_state_cannot_confirm_default_interval(self):
        with tempfile.TemporaryDirectory() as td:
            frame_json = self.frame_json(Path(td))
            with patch("steve5150.frameos_control._json_request", return_value={}):
                result = control.get_frameos_status(frame_json)
            self.assertIsNone(result["slideshowInterval"])
            self.assertIsNone(result["refreshInterval"])
            self.assertIsNone(result["fadeEnabled"])

    def test_set_preferences_sends_one_scene_command_and_confirms_order(self):
        status = {"sceneId": control.SLIDESHOW_ID, "slideshowInterval": 30,
                  "refreshInterval": 30, "fadeEnabled": False, "imageOrder": "alphabetical"}
        with patch.object(control, "_access_key", return_value="test-key"), patch.object(
            control, "_json_request"
        ) as request, patch.object(control, "get_frameos_status", side_effect=[{**status, "imageOrder": "random"}, status]), patch.object(
            control.time, "sleep"
        ):
            self.assertEqual(control.set_slideshow_preferences("unused", 30, "alphabetical"), status)
        request.assert_called_once_with("http://127.0.0.1:8787", "test-key", "/event/setCurrentScene", payload={
            "sceneId": control.SLIDESHOW_ID,
            "state": {"cycleSeconds": 30, "refreshInterval": 30, "fadeSeconds": -1,
                      "imageOrder": "alphabetical", "navCommand": "hold"},
        })

    def test_native_preferences_enqueue_without_waiting_for_render(self):
        with patch.object(control, "_access_key", return_value="test-key"), patch.object(
            control, "_json_request"
        ) as request, patch.object(control, "get_frameos_status") as status:
            expected = {"slideshowInterval": 30, "imageOrder": "alphabetical"}
            self.assertEqual(control.set_slideshow_preferences("unused", 30, "alphabetical", wait=False), expected)
            status.assert_not_called()
            request.assert_called_once()

    def test_stale_refresh_interval_cannot_confirm_success(self):
        with tempfile.TemporaryDirectory() as td:
            frame_json = self.frame_json(Path(td))
            with patch("steve5150.frameos_control._json_request", return_value={}), patch(
                "steve5150.frameos_control.get_frameos_status",
                return_value={"sceneId": control.SLIDESHOW_ID, "slideshowInterval": 30,
                              "refreshInterval": 0.1, "fadeEnabled": False},
            ), patch("steve5150.frameos_control.time.monotonic", side_effect=[0, 0, 4]), patch(
                "steve5150.frameos_control.time.sleep"
            ):
                with self.assertRaises(control.FrameOSControlError):
                    control.set_slideshow_interval(frame_json, 30)

    def test_nonfinite_and_fractional_states_are_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            frame_json = self.frame_json(Path(td))
            for value in [float("nan"), float("inf"), 30.9, True]:
                with self.subTest(value=value), patch(
                    "steve5150.frameos_control._json_request",
                    return_value={"states": {control.SLIDESHOW_ID: {"cycleSeconds": value}}},
                ):
                    self.assertIsNone(control.get_frameos_status(frame_json)["slideshowInterval"])

    def test_refresh_pacing_can_be_confirmed_by_explicit_scene_field_role(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            frame_json = self.frame_json(root)
            (root / "scenes.json").write_text(json.dumps([
                {"id": control.SLIDESHOW_ID, "fields": [
                    {"name": "cycleSeconds", "role": "refreshInterval"}
                ]}
            ]))
            with patch("steve5150.frameos_control._json_request", return_value={
                "states": {control.SLIDESHOW_ID: {"cycleSeconds": 30, "fadeSeconds": -1}}
            }):
                self.assertEqual(control.get_frameos_status(frame_json)["refreshInterval"], 30)

    def test_unrelated_field_role_cannot_confirm_refresh_pacing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            frame_json = self.frame_json(root)
            (root / "scenes.json").write_text(json.dumps([
                {"id": control.SLIDESHOW_ID, "fields": [
                    {"name": "other", "role": "refreshInterval"}
                ]}
            ]))
            with patch("steve5150.frameos_control._json_request", return_value={
                "states": {control.SLIDESHOW_ID: {"cycleSeconds": 30, "fadeSeconds": -1}}
            }):
                self.assertIsNone(control.get_frameos_status(frame_json)["refreshInterval"])

    def test_provisioned_private_config_reads_active_runtime_binding(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / 'private-state'
            state.mkdir()
            frame_json = self.frame_json(state)
            runtime = root / 'runtime-scenes.json'
            runtime.write_text(json.dumps([{'id': control.SLIDESHOW_ID, 'fields': [
                {'name': 'cycleSeconds', 'role': 'refreshInterval'}]}]))
            with patch.object(control, 'PROVISIONED_FRAME_JSON', frame_json), patch.object(
                control, 'RUNTIME_SCENES_JSON', runtime
            ), patch.object(control, '_json_request', return_value={
                'sceneId': control.SLIDESHOW_ID,
                'states': {control.SLIDESHOW_ID: {'cycleSeconds': 300, 'fadeSeconds': -1}}
            }):
                self.assertEqual(control.get_frameos_status(frame_json)['refreshInterval'], 300)
                self.assertEqual(control.set_slideshow_interval(frame_json, 300)['refreshInterval'], 300)

    def test_provisioned_config_does_not_infer_missing_runtime_binding(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            frame_json = self.frame_json(root)
            (root / 'scenes.json').write_text(json.dumps([{'id': control.SLIDESHOW_ID, 'fields': [
                {'name': 'cycleSeconds', 'role': 'refreshInterval'}]}]))
            with patch.object(control, 'PROVISIONED_FRAME_JSON', frame_json), patch.object(
                control, 'RUNTIME_SCENES_JSON', root / 'missing-runtime.json'
            ), patch.object(control, '_json_request', return_value={
                'states': {control.SLIDESHOW_ID: {'cycleSeconds': 300, 'fadeSeconds': -1}}
            }):
                self.assertIsNone(control.get_frameos_status(frame_json)['refreshInterval'])


if __name__ == "__main__":
    unittest.main()
