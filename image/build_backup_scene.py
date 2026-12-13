"""Native-only Backup submenu and a sixth main-menu tile. No SSMP actions."""
import base64
import copy
import json
from pathlib import Path
from build_status_scene import scene as status_scene, MENU

BACKUP='51505150-5150-4515-8515-4241434b5550'


def action_app(action):
    literal=lambda name:base64.b64encode((name+'\n').encode()).decode()
    if action=='backup':
        selection='if (!p || !p.available || !p.enrolled || !["ready","preview"].includes(p.state)) return null; const payload="'+literal('backup')+'";'
    elif action=='restore':
        selection='if (!p || !p.available || !p.enrolled || !["ready","preview"].includes(p.state)) return null; const payload=p.state==="preview" && p.preview ? "'+literal('restore')+'" : "'+literal('preview')+'";'
    else:
        selection='const payload=p && p.state==="preview" ? "'+literal('cancel')+'" : "'+literal('status')+'";'
    script='export function run(app, context) { let p,d; try {d=frameos.fetchJson("http://127.0.0.1:5151/internal/frame-status");p=d.backupPanel;} catch (_) {p=null;} if (d && typeof d.freeBytes === "number" && d.freeBytes < 104857600) return null; '+selection+' if (!frameos.writeAsset(".steve-control/backup-request",payload)) frameos.log("Backup request could not be sent"); return null; }\n'
    config={'name':'Steve fixed backup '+action,'category':'logic','version':'1.0.0','fields':[],'output':[]}
    return {'name':config['name'],'category':'logic','description':'Fixed local data backup request.','output':[],
            'sources':{'config.json':json.dumps(config)+'\n','app.js':script}}


def scene(source):
    result=copy.deepcopy(status_scene(source));result['id']=BACKUP;result['name']='Backup & Restore'
    result['settings']['refreshInterval']=5
    result['nodes']=[n for n in result['nodes'] if not n['id'].startswith('status-storage-')]
    result['edges']=[e for e in result['edges'] if not any(e[k].startswith('status-storage-') for k in ('source','target'))]
    result['apps']['steveStatus']['sources']['app.js']=(Path(source)/'steve-backup.js').read_text(encoding='utf-8')
    for n in result['nodes']:
        if n['id']=='status-timeout-code':n['data']['codeJS']=n['data']['codeJS'].replace('>= 60','>= 180')
        if n['id']=='status-refresh-go':n['type']='app';n['data']={'keyword':'steveBackupRefresh','config':{}}
    def node(name,kind,data):return {'id':name,'type':kind,'position':{'x':0,'y':0},'data':data,'width':240,'height':100}
    def edge(name,a,b,sh='next',th='prev',kind='appNodeEdge'):
        result['edges'].append({'id':name,'source':a,'target':b,'sourceHandle':sh,'targetHandle':th,'type':kind})
    for key,x,keyword in [('backup',32,'steveBackupNow'),('restore',524,'steveBackupRestore')]:
        code=f'Number(context.payload.x)>={x} && Number(context.payload.x)<{x+468} && Number(context.payload.y)>=384 && Number(context.payload.y)<480'
        result['nodes'] += [node(key+'-hit','code',{'code':'','codeJS':code,'codeArgs':[],'codeOutputs':[{'name':'condition','type':'boolean'}]}),
            node(key+'-if','app',{'keyword':'logic/ifElse','config':{}}),node(key+'-request','app',{'keyword':keyword,'config':{}})]
        edge(key+'-condition',key+'-hit',key+'-if','fieldOutput','fieldInput/condition','codeNodeEdge')
        edge(key+'-request',key+'-if',key+'-request','field/thenNode')
        edge(key+'-render',key+'-request','status-open-render')
    edge('backup-tap','status-tap-set','backup-if')
    edge('backup-else','backup-if','restore-if','field/elseNode')
    edge('restore-else','restore-if','status-back-if','field/elseNode')
    result['nodes'].append(node('backup-open-request','app',{'keyword':'steveBackupRefresh','config':{}}))
    for e in result['edges']:
        if e['source']=='status-open-set' and e['target']=='status-open-render':e['target']='backup-open-request'
    edge('backup-open-render','backup-open-request','status-open-render')
    edge('backup-refresh-render','status-refresh-go','status-open-render')
    result['apps'].update({'steveBackupNow':action_app('backup'),'steveBackupRestore':action_app('restore'),'steveBackupRefresh':action_app('status')})
    return result


def menu_route(menu):
    menu=copy.deepcopy(menu)
    if any(n['id']=='menu-backup-go' for n in menu['nodes']):return menu
    nodes={n['id']:n for n in menu['nodes']}
    nodes['menu-direct-hit']['data']['codeJS']=nodes['menu-direct-hit']['data']['codeJS'].replace('x < 992','x < 500')
    nodes['menu-direct-text']['data']['config']['text']='^(31)START UPLOAD WI-FI\n^(22)Scan to add photos'
    def clone(source,name):
        n=copy.deepcopy(nodes[source]);n['id']=name;return n
    split=clone('menu-grid','menu-backup-row')
    split['data']['config'].update({'rows':'1','columns':'2','gap':'24','margin':'0','width_ratios':'1 1','height_ratios':'1'})
    bg=clone('menu-direct-bg','menu-backup-bg');bg['data']['config'].update({'startColor':'#29476d','endColor':'#17223b'})
    text=clone('menu-direct-text','menu-backup-text');text['data']['config']['text']='^(31)BACKUP & RESTORE\n^(22)Private external drive'
    hit=clone('menu-direct-hit','menu-backup-hit');hit['data']['codeJS']='Number(context.payload.x)>=524 && Number(context.payload.x)<992 && Number(context.payload.y)>=440 && Number(context.payload.y)<568'
    condition=clone('menu-direct-if','menu-backup-if')
    go=clone('menu-direct-home','menu-backup-go');go['data']['config']['sceneId']=BACKUP
    menu['nodes'] += [split,bg,text,hit,condition,go]
    for e in menu['edges']:
        if e['id']=='menu-e-layout-direct':e['target']='menu-backup-row'
        if e['id']=='menu-e-direct-else':e['target']='menu-backup-if'
    for name,a,b,sh,th,kind in [
        ('left','menu-backup-row','menu-direct-bg','field/render_functions[1][1]','prev','appNodeEdge'),
        ('right','menu-backup-row','menu-backup-bg','field/render_functions[1][2]','prev','appNodeEdge'),
        ('text','menu-backup-bg','menu-backup-text','next','prev','appNodeEdge'),
        ('image','menu-backup-bg','menu-backup-text','fieldOutput','fieldInput/inputImage','codeNodeEdge'),
        ('hit','menu-backup-hit','menu-backup-if','fieldOutput','fieldInput/condition','codeNodeEdge'),
        ('go','menu-backup-if','menu-backup-go','field/thenNode','prev','appNodeEdge'),
        ('else','menu-backup-if','menu-tap-refresh','field/elseNode','prev','appNodeEdge')]:
        menu['edges'].append({'id':'menu-e-backup-'+name,'source':a,'target':b,'sourceHandle':sh,'targetHandle':th,'type':kind})
    return menu


if __name__=='__main__':
    source=Path(__file__).resolve().parents[1]/'scenes'
    menu=source/'steve-5150-control-menu.json'
    menu.write_text(json.dumps(menu_route(json.loads(menu.read_text(encoding='utf-8'))),indent=2)+'\n',encoding='utf-8',newline='\n')
    (source/'steve-5150-backup.json').write_text(json.dumps(scene(source),indent=2)+'\n',encoding='utf-8',newline='\n')
