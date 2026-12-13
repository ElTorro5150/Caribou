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
export async function perform(k,device){
  if(!Object.hasOwn(labels,k) || !device.read().screenAwake) throw Error('Display unavailable');
  const key=JSON.parse(readFileSync('/opt/steveos/frameos-smoke/frame.json','utf8')).frameAccessKey;
  if(!key) throw Error('Frame not ready');
  const url=path=>'http://127.0.0.1:8787/'+path+'?k='+encodeURIComponent(key);
  const {sceneId}=await (await call(url('states'))).json();
  if(sceneId!==slide && sceneId!==scenes.weather) throw Error('Frame busy');
  if(k==='cowbell'){
    await call('http://127.0.0.1:8788/voice-cowbell',{method:'POST',headers:{'X-SteveOS-Action':'voice-cowbell'}});
  }else if(sceneId!==scenes[k]){
    await call(url('event/setCurrentScene'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sceneId:scenes[k]})});
  }
}
export async function addActions(node,dir,device,serial){
  const bridge=await node.add(new Endpoint(AggregatorEndpoint,{id:'lou-actions'}));
  const buttons=[];
  for(const [k,name] of Object.entries(labels)){
    let last=-Infinity,busy=false;
    class Trigger extends OnOffServer {
      async on(){
        if(busy || !enabled(dir).includes(k) || performance.now()-last<2000) return;
        busy=true;
        try{
          await (device.perform?device.perform(k):perform(k,device));
          last=performance.now();
          super.on();
        } catch {throw Error('Action unavailable')}
        finally{busy=false}
      }
      async toggle(){await this.on()}
    }
    const uniqueId=createHash('sha256').update(serial+'/'+k).digest('hex').slice(0,32);
    const ep=await bridge.add(new Endpoint(OnOffPlugInUnitDevice.with(Trigger,BridgedDeviceBasicInformationServer),
      {id:k,onOff:{onOff:false},bridgedDeviceBasicInformation:{nodeLabel:name,productName:name,uniqueId,reachable:true}}));
    buttons.push({ep,Trigger});
  }
  return async()=>{
    for(const {ep,Trigger} of buttons) if(ep.state.onOff.onOff) await ep.act(a=>a.get(Trigger).off());
  };
}
