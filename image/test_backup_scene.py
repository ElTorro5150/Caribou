import json
from pathlib import Path
import unittest
from build_backup_scene import scene,menu_route,BACKUP
from assemble_scenes import assemble


class BackupSceneTests(unittest.TestCase):
    def test_deterministic_native_only_menu_and_scene(self):
        source=Path(__file__).resolve().parents[1]/'scenes'
        page=json.loads((source/'steve-5150-backup.json').read_text(encoding='utf-8'))
        menu=json.loads((source/'steve-5150-control-menu.json').read_text(encoding='utf-8'))
        self.assertEqual(page,scene(source));self.assertEqual(menu,menu_route(menu))
        self.assertEqual(next(n for n in menu['nodes'] if n['id']=='menu-backup-go')['data']['config']['sceneId'],BACKUP)
        raw=assemble(source);self.assertLessEqual(len(raw),262144)
        self.assertEqual(len(json.loads(raw)),9)
        self.assertIn('backup-open-request',{n['id'] for n in page['nodes']})


if __name__=='__main__':unittest.main()
