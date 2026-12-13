"""Deterministically generate the public native Status scene and menu route."""
import copy
import json
from pathlib import Path
STATUS='51505150-5150-4515-8515-535441545553'
MENU='4607bd7e-9825-5284-be7d-5e51f4815345'
HOME='7a78b1af-7446-4c63-9ac2-1a07a52d5c72'


def scene(source):
    source=Path(source)
    menu=json.loads((source/'steve-5150-control-menu.json').read_text(encoding='utf-8'))
    names={'menu-open','menu-open-now','menu-open-set','menu-open-render','menu-render',
        'menu-timeout-code','menu-timeout-if','menu-timeout-home','menu-tap','menu-tap-now','menu-tap-set'}
    nodes=[copy.deepcopy(n) for n in menu['nodes'] if n['id'] in names]
    edges=[copy.deepcopy(e) for e in menu['edges'] if e['source'] in names and e['target'] in names]
    for n in nodes:
        n['id']=n['id'].replace('menu-','status-')
        if n['id']=='status-timeout-code':n['data']['codeJS']=n['data']['codeJS'].replace('>= 30','>= 60')
    for e in edges:
        for k in ('id','source','target'):e[k]=e[k].replace('menu-','status-')
    def node(id,type,data):nodes.append({'id':id,'type':type,'position':{'x':0,'y':0},'data':data,'width':220,'height':120})
    def edge(a,b,sh='next',th='prev'):
        edges.append({'id':'e-'+str(len(edges)),'source':a,'target':b,'sourceHandle':sh,'targetHandle':th,
                      'type':'codeNodeEdge' if th.startswith('fieldInput/') else 'appNodeEdge'})
    node('status-data','app',{'keyword':'steveStatus','config':{}})
    node('status-image','app',{'keyword':'render/image','config':{'blendMode':'normal','placement':'stretch'}})
    edge('status-timeout-if','status-image','field/elseNode')
    edge('status-data','status-image','fieldOutput','fieldInput/image')
    for index,(name,start,end,target) in enumerate((('back',32,336,MENU),('refresh',360,664,None),('home',688,992,HOME))):
        code='(() => { const x=Number(context.payload.x),y=Number(context.payload.y); return x>='+str(start)+' && x<'+str(end)+' && y>=520 && y<578; })()'
        node('status-'+name+'-hit','code',{'code':'','codeJS':code,'codeArgs':[],'codeOutputs':[{'name':'condition','type':'boolean'}]})
        node('status-'+name+'-if','app',{'keyword':'logic/ifElse','config':{}})
        node('status-'+name+'-go','dispatch',{'keyword':'setCurrentScene' if target else 'render','config':{'sceneId':target} if target else {}})
        edge('status-'+name+'-hit','status-'+name+'-if','fieldOutput','fieldInput/condition')
        edge('status-'+name+'-if','status-'+name+'-go','field/thenNode')
    node('status-storage-hit','code',{'code':'','codeJS':'Number(context.payload.x)>=32 && Number(context.payload.x)<500 && Number(context.payload.y)>=244 && Number(context.payload.y)<356','codeArgs':[],'codeOutputs':[{'name':'condition','type':'boolean'}]})
    node('status-storage-if','app',{'keyword':'logic/ifElse','config':{}})
    node('status-storage-go','dispatch',{'keyword':'setCurrentScene','config':{'sceneId':'51505150-5150-4515-8515-53544f524147'}})
    edge('status-storage-hit','status-storage-if','fieldOutput','fieldInput/condition')
    edge('status-storage-if','status-storage-go','field/thenNode')
    edge('status-storage-if','status-back-if','field/elseNode')
    edge('status-tap-set','status-storage-if')
    edge('status-back-if','status-refresh-if','field/elseNode')
    edge('status-refresh-if','status-home-if','field/elseNode')
    edge('status-home-if','status-refresh-go','field/elseNode')
    script=(source/'steve-status.js').read_text(encoding='utf-8')
    config={'name':'Steve Status','category':'data','description':'Read-only local appliance health',
            'version':'1.0.0','fields':[],'output':[{'name':'image','type':'image'}]}
    app={**{k:v for k,v in config.items() if k not in ('fields','version')},'sources':{
        'config.json':json.dumps(config,indent=2)+'\n','app.js':script}}
    return {'id':STATUS,'name':'Steve Status','settings':{'refreshInterval':15,'backgroundColor':'#0b1020','execution':'interpreted'},
            'fields':copy.deepcopy(menu['fields']),'nodes':nodes,'edges':edges,'apps':{'steveStatus':app}}


def menu_route(menu):
    menu=copy.deepcopy(menu)
    text=next(n for n in menu['nodes'] if n['id']=='menu-status-text')
    text['data']['config']['text']='^(42)STATUS\n^(23)Health and information'
    if any(n['id']=='menu-status-go' for n in menu['nodes']):return menu
    menu['nodes'] += [
        {'id':'menu-status-hit','type':'code','position':{'x':0,'y':0},'data':{'code':'',
         'codeJS':'(() => { const x=Number(context.payload.x),y=Number(context.payload.y); return x>=32 && x<500 && y>=236 && y<416; })()',
         'codeArgs':[],'codeOutputs':[{'name':'condition','type':'boolean'}]},'width':220,'height':120},
        {'id':'menu-status-if','type':'app','position':{'x':0,'y':0},'data':{'keyword':'logic/ifElse','config':{}},'width':220,'height':120},
        {'id':'menu-status-go','type':'dispatch','position':{'x':0,'y':0},'data':{'keyword':'setCurrentScene','config':{'sceneId':STATUS}},'width':220,'height':120}]
    next(e for e in menu['edges'] if e['id']=='menu-e-system-else')['target']='menu-status-if'
    for name,a,b,sh,th,type in [('hit','menu-status-hit','menu-status-if','fieldOutput','fieldInput/condition','codeNodeEdge'),
        ('then','menu-status-if','menu-status-go','field/thenNode','prev','appNodeEdge'),
        ('else','menu-status-if','menu-direct-if','field/elseNode','prev','appNodeEdge')]:
        menu['edges'].append({'id':'menu-e-status-'+name,'source':a,'target':b,'sourceHandle':sh,'targetHandle':th,'type':type})
    return menu


if __name__=='__main__':
    source=Path(__file__).resolve().parents[1]/'scenes'
    menu=source/'steve-5150-control-menu.json'
    menu.write_text(json.dumps(menu_route(json.loads(menu.read_text(encoding='utf-8',newline='\n'))),indent=2)+'\n',encoding='utf-8',newline='\n')
    (source/'steve-5150-status.json').write_text(json.dumps(scene(source),indent=2)+'\n',encoding='utf-8',newline='\n')
