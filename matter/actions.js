// Local destinations only. Never send calendar content, photos or a FrameOS key to Matter.
import {Endpoint} from '@matter/main';
import {AggregatorEndpoint} from '@matter/main/endpoints/aggregator';
import {OnOffPlugInUnitDevice} from '@matter/main/devices/on-off-plug-in-unit';
import {BridgedDeviceBasicInformationServer} from '@matter/main/behaviors/bridged-device-basic-information';
import {OnOffServer} from '@matter/main/behaviors/on-off';
import {createHash} from 'node:crypto';
import {readFileSync,existsSync,writeFileSync,rmSync} from 'node:fs';
import {join} from 'node:path';

export const labels={weather:'Lou Weather',calendar:'Lou Calendar',cowbell:'More Cowbell'};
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
export async function addActions(node,dir,device,serial){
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
