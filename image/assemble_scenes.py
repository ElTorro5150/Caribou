"""Assemble the reviewed public scenes; never read installed frame state."""
import json
from pathlib import Path

SLIDESHOW='7a78b1af-7446-4c63-9ac2-1a07a52d5c72'
SOURCES=('steve-local-swipe.json','steve-5150-control-menu.json','steve-5150-upload-qr.json',
         'steve-5150-system.json','steve-5150-interval.json','steve-5150-display-schedule.json','steve-5150-status.json','steve-5150-storage.json','steve-5150-backup.json')
ORIGIN='@@STEVE_ORIGIN@@'


def assemble(source):
    scenes=[]
    for name in SOURCES:
        value=json.loads((Path(source)/name).read_text(encoding="utf-8"))
        if isinstance(value,list):
            if len(value)!=1:raise ValueError('single-slideshow-source-required')
            value=value[0]
        if not isinstance(value,dict) or not isinstance(value.get('nodes'),list) or not isinstance(value.get('id'),str):
            raise ValueError('invalid-public-scene')
        scenes.append(value)
    ids={scene['id'] for scene in scenes}
    if len(ids)!=len(SOURCES) or scenes[0]['id']!=SLIDESHOW:raise ValueError('invalid-clean-scene-inventory')
    for scene in scenes:
        nodes={node['id'] for node in scene['nodes']}
        if len(nodes)!=len(scene['nodes']):raise ValueError('duplicate-scene-node')
        for edge in scene.get('edges',[]):
            if edge['source'] not in nodes or edge['target'] not in nodes:raise ValueError('dangling-scene-edge')
        for node in scene['nodes']:
            data=node.get('data',{})
            if node.get('type')=='dispatch' and data.get('keyword')=='setCurrentScene':
                if data.get('config',{}).get('sceneId') not in ids:raise ValueError('unknown-scene-route')
    raw=json.dumps(scenes,separators=(',',':'),ensure_ascii=False).replace('https://steve.local:5150',ORIGIN)
    if ORIGIN not in raw or len(raw.encode())>262144:raise ValueError('invalid-clean-scene-template')
    return (raw+'\n').encode()
