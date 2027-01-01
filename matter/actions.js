// Local destinations only. Never send calendar content, photos or a FrameOS key to Matter.
import {Endpoint} from '@matter/main';
import {AggregatorEndpoint} from '@matter/main/endpoints/aggregator';
import {OnOffPlugInUnitDevice} from '@matter/main/devices/on-off-plug-in-unit';
import {BridgedDeviceBasicInformationServer} from '@matter/main/behaviors/bridged-device-basic-information';
import {OnOffServer} from '@matter/main/behaviors/on-off';
import {createHash,randomUUID} from 'node:crypto';
import {readFileSync,existsSync,writeFileSync,rmSync,renameSync,lstatSync} from 'node:fs';
import {dirname,join} from 'node:path';

export const labels={weather:'Lou Weather',calendar:'Lou Calendar',cowbell:'More Cowbell'};
const defaults={screen:'Caribou Screen',...labels,extras:'Lou Extras'};

// The Matter limit is measured in UTF-8 bytes. Keep names separate from
// endpoint IDs, serials, product names, permission files and commissioning.
function cleanName(value){
  if(typeof value!=='string' || /[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(value)) return;
  const name=value.trim().normalize('NFC');
  if(name && Buffer.byteLength(name)<=32) return name;
}
function unique(names){
  const folded=Object.values(names).map(n=>n.normalize('NFKC').toUpperCase().replace(/\s/gu,''));
  return new Set(folded).size===folded.length;
}
// Only display preferences participate in owner backups. Keep the original
// Beta 2 file as a read fallback until a new edit or restore supersedes it.
function labelFile(dir){
  const prefs=process.env.CARIBOU_PREFERENCES_DIR;
  return prefs ? join(prefs,'matter_labels.json') : join(dir,'labels.json');
}
function overrides(dir){
  let file=labelFile(dir);
  let stat=lstatSync(file,{throwIfNoEntry:false});
  if(!stat && process.env.CARIBOU_PREFERENCES_DIR){
    file=join(dir,'labels.json');
    stat=lstatSync(file,{throwIfNoEntry:false});
  }
  if(!stat) return {};
  if(!stat.isFile() || stat.nlink!==1 || stat.size>2048) throw Error('Invalid label file');
  const saved=JSON.parse(readFileSync(file,'utf8'));
  if(!saved || typeof saved!=='object' || Array.isArray(saved) ||
     !Object.entries(saved).every(([k,v])=>Object.hasOwn(defaults,k) && cleanName(v)===v) ||
     !unique({...defaults,...saved})) throw Error('Invalid labels');
  return saved;
}
function target(node,key){
  if(Object.hasOwn(labels,key)){
    return [node.parts.get('lou-actions').parts.get(key),'bridgedDeviceBasicInformation'];
  }
  return [node,'basicInformation'];
}

// The service serializes these requests with pause/resume and node startup.
// Stage the file first. Restore each previous label if either bridge refuses.
export async function deviceNames(dir,op,nodes){
  let saved;
  try{saved=overrides(dir)}catch{return {labels:defaults,nameError:'Cannot read saved names.'}}
  const current={...defaults,...saved};
  const fail=nameError=>({labels:current,nameError});
  if(op==='names') return {labels:current};
  let data;
  try{data=JSON.parse(op.slice('rename:'.length))}catch{return fail('Invalid name request.')}
  const key=data?.key;
  if(typeof key!=='string' || !Object.hasOwn(defaults,key) || Object.keys(data).length!==2){
    return fail('Choose a valid device.');
  }
  const name=cleanName(data.name);
  if(!name) return fail('Use 1 to 32 UTF-8 bytes of text.');
  const next={...current,[key]:name};
  if(!unique(next)) return fail('That name is already in use.');
  const file=labelFile(dir);
  const temp=join(dirname(file),'.labels-'+randomUUID());
  const undo=[];
  try{
    writeFileSync(temp,JSON.stringify({...saved,[key]:name})+'\n',{flag:'wx',mode:0o600,flush:true});
    for(const [root,node] of Object.entries(nodes)){
      if(!node || (root!==key && !Object.hasOwn(labels,key))) continue;
      const [ep,cluster]=target(node,key);
      const before=ep.state[cluster].nodeLabel;
      if(before===name) continue;
      await ep.set({[cluster]:{nodeLabel:name}});
      undo.push(()=>ep.set({[cluster]:{nodeLabel:before}}));
    }
    renameSync(temp,file);
    return {labels:next};
  }catch{
    await Promise.allSettled(undo.map(restore=>restore()));
    try{rmSync(temp,{force:true})}catch{}
    return fail('Could not save name. Try again.');
  }
}

const slide='7a78b1af-7446-4c63-9ac2-1a07a52d5c72';
const scenes={weather:'51505150-5150-4515-8515-574541544852',calendar:'51505150-5150-4515-8515-43414c454e44'};
export function enabled(dir){
  return Object.keys(labels).filter(k=>existsSync(join(dir,'allow-'+k)));
}
export function configure(dir,op){
  const [mode,k]=op.split(':');
  if(!Object.hasOwn(labels,k)) throw Error('Unknown action');
  const file=join(dir,'allow-'+k);
  if(mode==='allow') writeFileSync(file,'1',{mode:0o600,flush:true});
  else if(mode==='deny') rmSync(file,{force:true});
  else throw Error('Unknown operation');
}
async function call(url,opts={}){
  const response=await fetch(url,{...opts,redirect:'error',signal:AbortSignal.timeout(2000)});
  if(!response.ok) throw Error('Frame not ready');
  return response;
}
function frameUrl(path){
  const key=JSON.parse(readFileSync('/opt/steveos/frameos-smoke/frame.json','utf8')).frameAccessKey;
  if(!key) throw Error('Frame not ready');
  return 'http://127.0.0.1:8787/'+path+'?k='+encodeURIComponent(key);
}
async function scene(){
  return (await (await call(frameUrl('states'))).json()).sceneId;
}
function local(name){
  return call('http://127.0.0.1:8788/'+name,{method:'POST',headers:{'X-SteveOS-Action':name}});
}
export async function perform(k,device,on=true){
  if(!Object.hasOwn(labels,k) || !device.read().screenAwake) throw Error('Display unavailable');
  const current=await scene();
  if(!on && (k==='cowbell'||current!==scenes[k]))return;
  if(current===scenes.calendar) await local('voice-calendar-ready');
  else if(current!==slide && current!==scenes.weather) throw Error('Frame busy');
  if(k==='cowbell')return local('voice-cowbell');
  const target=on?scenes[k]:slide;
  if(current!==target)await call(frameUrl('event/setCurrentScene'),{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({sceneId:target})});
}
const observations=new WeakMap();
async function displayed(device){
  if(device.perform)return device.view?.();
  if(!device.read().screenAwake)return;
  const prior=observations.get(device);
  if(prior && performance.now()-prior.time<300)return prior.id;
  const id=await scene();
  observations.set(device,{time:performance.now(),id});
  return id;
}
export async function addActions(node,dir,device,serial,root='screen'){
  const bridge=await node.add(new Endpoint(AggregatorEndpoint,{id:'lou-actions'}));
  const buttons=[];
  for(const [k,name] of Object.entries(labels)){
    let last=-Infinity,busy=false;
    class Trigger extends OnOffServer {
      async on(){
        if(busy || !enabled(dir).includes(k) || (k==='cowbell' && performance.now()-last<2000)) return;
        busy=true;
        try{
          await (device.perform?device.perform(k):perform(k,device));
          last=performance.now();
          observations.delete(device);
          super.on();
        } catch {throw Error('Action unavailable')}
        finally{busy=false}
      }
      async off(){
        if(k!=='cowbell' && enabled(dir).includes(k)){
          if(device.perform)await device.perform(k,false);
          else await perform(k,device,false);
          observations.delete(device);
        }
        super.off();
      }
      async toggle(){
        if(k!=='cowbell' && this.state.onOff)await this.off();
        else await this.on();
      }
    }
    const uniqueId=createHash('sha256').update(serial+'/'+k).digest('hex').slice(0,32);
    const ep=await bridge.add(new Endpoint(OnOffPlugInUnitDevice.with(Trigger,BridgedDeviceBasicInformationServer),
      {id:k,onOff:{onOff:false},bridgedDeviceBasicInformation:{nodeLabel:name,productName:name,uniqueId,reachable:true}}));
    buttons.push({ep,k});
  }
  // Reapply explicit local choices after Matter restores its own state.
  // Leave untouched labels alone, including names assigned by a controller.
  let saved;
  try{saved=overrides(dir)}catch{saved={}}
  for(const [key,nodeLabel] of Object.entries(saved)){
    if(key!==root && !Object.hasOwn(labels,key)) continue;
    const [ep,cluster]=target(node,key);
    if(ep.state[cluster].nodeLabel!==nodeLabel) await ep.set({[cluster]:{nodeLabel}});
  }
  return async()=>{
    const allowed=enabled(dir);
    let current;
    if(allowed.some(k=>k!=='cowbell')){
      try{current=await displayed(device)}catch{/* Preserve power control if FrameOS is starting. */}
    }
    for(const {ep,k} of buttons){
      const onOff=k!=='cowbell' && allowed.includes(k) && current===scenes[k];
      if(ep.state.onOff.onOff!==onOff) await ep.set({onOff:{onOff}});
    }
  };
}
