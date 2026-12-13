import json
from pathlib import Path
import unittest
from assemble_scenes import assemble
from build_status_scene import scene, menu_route, STATUS
from build_storage_scene import storage_scene, STORAGE


class StatusSceneTests(unittest.TestCase):
    def test_public_scene_generator_routes_and_bounded_provisioning_inventory(self):
        source=Path(__file__).resolve().parents[1]/'scenes'
        actual=json.loads((source/'steve-5150-status.json').read_text(encoding='utf-8'))
        self.assertEqual(actual,scene(source))
        menu=json.loads((source/'steve-5150-control-menu.json').read_text(encoding='utf-8'))
        self.assertEqual(menu_route(menu),menu)
        data=assemble(source);scenes=json.loads(data)
        self.assertEqual(len(scenes),9)
        self.assertEqual(sum(s['id']==STATUS for s in scenes),1)
        self.assertLessEqual(len(data),262144)
        self.assertIn('menu-direct-launch',{n['id'] for n in menu['nodes']})

    def test_storage_page_routes_back_next_and_slideshow(self):
        source=Path(__file__).resolve().parents[1]/'scenes'
        page=storage_scene(source)
        self.assertEqual(json.loads((source/'steve-5150-storage.json').read_text(encoding='utf-8')),page)
        self.assertEqual(page['id'],STORAGE)
        nodes={n['id']:n['data'] for n in page['nodes']}
        self.assertEqual(nodes['status-back-go']['config']['sceneId'],STATUS)
        self.assertIn('storagePage',nodes['storage-page-code']['codeJS'])
        self.assertTrue(any(e['source']=='status-tap-set' and e['target']=='status-back-if' for e in page['edges']))
        self.assertTrue(any(e['source']=='status-refresh-if' and e['target']=='storage-page-set' for e in page['edges']))
