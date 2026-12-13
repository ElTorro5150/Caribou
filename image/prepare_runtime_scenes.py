"""Replace upstream's compiled demonstration registry for the clean appliance.

The pinned runtime chooses this registry's default before persisted/config state.
Its built-in demo renders bird.png, so frame.json cannot select our slideshow.
Keep the public slideshow as the compiled startup ID and load all six actual
scenes through the ordinary interpreted-scene loader.
"""
import hashlib
import json
from pathlib import Path
import sys
from assemble_scenes import assemble, SLIDESHOW


def prepare(source, appliance):
    source, appliance = Path(source), Path(appliance)
    scenes = json.loads(assemble(appliance/'scenes'))
    if scenes[0]['id'] != SLIDESHOW:
        raise ValueError('reviewed-startup-slideshow-required')
    target = source/'frameos/src/scenes/scenes.nim'
    original = target.read_text(encoding='utf-8')
    if 'import default as defaultScene' not in original or 'some("default".SceneId)' not in original:
        raise ValueError('expected-pinned-demonstration-registry-required')
    registry = (
        'import frameos/types\nimport tables, options\n\n'
        f'let defaultSceneId* = some("{SLIDESHOW}".SceneId)\n'
        'const sceneOptions*: array[0, tuple[id: SceneId, name: string]] = []\n\n'
        'proc getExportedScenes*(): Table[SceneId, ExportedScene] =\n'
        '  result = initTable[SceneId, ExportedScene]()\n')
    target.write_text(registry, encoding='utf-8')
    return {'startupSceneId': SLIDESHOW,
            'startupRegistrySha256': hashlib.sha256(registry.encode()).hexdigest(),
            'compiledDemonstrationRemoved': True}


if __name__ == '__main__':
    print(json.dumps(prepare(sys.argv[1], sys.argv[2]), sort_keys=True))
