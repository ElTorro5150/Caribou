"""Deterministic storage detail page; no mounts or privileged actions."""
import copy
import json
from pathlib import Path
from build_status_scene import scene, STATUS

STORAGE = '51505150-5150-4515-8515-53544f524147'


def storage_scene(source):
    result = copy.deepcopy(scene(source))
    result['id'] = STORAGE
    result['name'] = 'Steve Storage'
    result['nodes'] = [n for n in result['nodes'] if not n['id'].startswith('status-storage-')]
    result['edges'] = [e for e in result['edges'] if not any(e[k].startswith('status-storage-') for k in ('source', 'target'))]
    result['edges'].append({'id': 'storage-tap-route', 'source': 'status-tap-set', 'target': 'status-back-if',
                           'sourceHandle': 'next', 'targetHandle': 'prev', 'type': 'appNodeEdge'})
    for e in result['edges']:
        if e['source'] == 'status-tap-set':
            e['target'] = 'status-back-if'
        if e['source'] == 'status-refresh-if' and e['sourceHandle'] == 'field/thenNode':
            e['target'] = 'storage-page-set'
    for n in result['nodes']:
        if n['id'] == 'status-back-go': n['data']['config']['sceneId'] = STATUS
    result['fields'].append({'name': 'storagePage', 'label': 'Storage page', 'type': 'float',
        'value': '0', 'persist': 'memory', 'access': 'private'})
    result['nodes'] += [
        {'id': 'storage-page-code', 'type': 'code', 'position': {'x': 0, 'y': 0},
         'data': {'code': '', 'codeJS': '(Number(state.storagePage || 0) + 1) % 4096',
                  'codeArgs': [], 'codeOutputs': [{'name': 'valueJson', 'type': 'json'}]}, 'width': 220, 'height': 100},
        {'id': 'storage-page-set', 'type': 'app', 'position': {'x': 0, 'y': 0},
         'data': {'keyword': 'logic/setAsState', 'config': {'stateKey': 'storagePage'}}, 'width': 220, 'height': 100}]
    for ident, a, b, sh, th, kind in [
        ('storage-page-value', 'storage-page-code', 'storage-page-set', 'fieldOutput', 'fieldInput/valueJson', 'codeNodeEdge'),
        ('storage-page-render', 'storage-page-set', 'status-refresh-go', 'next', 'prev', 'appNodeEdge')]:
        result['edges'].append({'id': ident, 'source': a, 'target': b, 'sourceHandle': sh, 'targetHandle': th, 'type': kind})
    result['apps']['steveStatus']['sources']['app.js'] = (Path(source) / 'steve-storage.js').read_text(encoding='utf-8')
    return result


if __name__ == '__main__':
    source = Path(__file__).resolve().parents[1] / 'scenes'
    (source / 'steve-5150-storage.json').write_text(json.dumps(storage_scene(source), indent=2)+'\n', encoding='utf-8',newline='\n')
