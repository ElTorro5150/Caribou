import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from prepare_runtime_scenes import prepare
from assemble_scenes import SLIDESHOW, assemble


class RuntimeStartupRegistry(unittest.TestCase):
    def test_public_scene_unicode_survives_windows_default_encoding(self):
        # Reproduce the QR arrow corruption when Windows defaults to CP1252.
        original = Path.read_text
        def windows_read(path, encoding=None, errors=None):
            return original(path, encoding=encoding or 'cp1252', errors=errors)
        appliance = Path(__file__).resolve().parents[1]
        with patch.object(Path, 'read_text', windows_read):
            scenes = json.loads(assemble(appliance/'scenes'))
        expected = json.loads((appliance/'scenes/steve-5150-display-schedule.json').read_text(encoding='utf-8'))
        actual = next(scene for scene in scenes if scene['id'] == expected['id'])
        self.assertEqual(actual, expected)
        qr = next(scene for scene in scenes if scene['id'] == '51505150-5150-4515-8515-515051505150')
        label = next(node for node in qr['nodes'] if node['id'] == 'qr-info-text')['data']['config']['text']
        self.assertIn('Unlock Uploader: Face ID', label)


    def test_real_public_scene_and_generated_registry_agree(self):
        appliance = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            registry = root/'frameos/src/scenes/scenes.nim'
            registry.parent.mkdir(parents=True)
            registry.write_text('import default as defaultScene\nlet defaultSceneId* = some("default".SceneId)\n')
            result = prepare(root, appliance)
            scenes = json.loads(assemble(appliance/'scenes'))
            self.assertEqual(result['startupSceneId'], scenes[0]['id'])
            self.assertEqual(result['startupSceneId'], SLIDESHOW)
            generated = registry.read_text()
            self.assertNotIn('import default', generated)
            self.assertNotIn('bird.png', generated)
            self.assertIn('some("'+scenes[0]['id']+'".SceneId)', generated)
            # Refuse accidentally preparing an already-modified registry.
            with self.assertRaises(ValueError):
                prepare(root, appliance)

    def test_unexpected_upstream_registry_is_preserved(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            registry = root/'frameos/src/scenes/scenes.nim'
            registry.parent.mkdir(parents=True)
            registry.write_text('unknown source')
            with self.assertRaises(ValueError):
                prepare(root, Path(__file__).resolve().parents[1])
            self.assertEqual(registry.read_text(), 'unknown source')
