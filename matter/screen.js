import {ServerNode, Endpoint, Logger, LogLevel} from '@matter/main';
import {OnOffPlugInUnitDevice} from '@matter/main/devices/on-off-plug-in-unit';
import {OnOffServer} from '@matter/main/behaviors/on-off';
import {randomBytes} from 'node:crypto';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import qr from 'qrcode';
import {addActions} from './actions.js';
import {panel} from './panel.js';

Logger.defaultLogLevel=LogLevel.ERROR;
process.umask(0o077);
export async function createScreen(device,dir){
  mkdirSync(dir,{recursive:true,mode:0o700});
  const serial=resolve(dir,'serial');
  try {writeFileSync(serial,randomBytes(12).toString('hex'),{flag:'wx'})}
  catch(e){if(e.code!=='EEXIST') throw e}
  class Power extends OnOffServer {
    async on(){await device.command(true); super.on()}
    async off(){await device.command(false); super.off()}
  }
  const node=await ServerNode.create({id:'caribou',commissioning:{enabled:false},network:{port:5540},
    productDescription:{name:'Caribou Screen',deviceType:OnOffPlugInUnitDevice.deviceType},
    basicInformation:{vendorName:'Caribou Lab',vendorId:0xfff1,productName:'Caribou Screen',
      productId:0x8000,serialNumber:readFileSync(serial,'utf8'),nodeLabel:'Caribou Screen'}});
  const screen=new Endpoint(OnOffPlugInUnitDevice.with(Power),{id:'screen',onOff:{onOff:device.read().screenAwake}});
  await node.add(screen);
  const resetButtons=await addActions(node,dir,device,readFileSync(serial,'utf8'));
  async function sync(){
    await resetButtons();
    const onOff=device.read().screenAwake;
    if(screen.state.onOff.onOff!==onOff) await screen.set({onOff:{onOff}});
  }
  await sync();
  return {node,screen,sync,Power};
}

// Only an explicit local action can open the initial window. Once paired,
// additional controllers must use the sharing flow of an existing admin.
export async function startScreen(node, allowPairing=false){
  await node.start();
  if(node.state.commissioning.commissioned || !allowPairing) return;
  await node.act(agent=>agent.commissioning.enterCommissionableMode());
  return node.state.commissioning.pairingCodes;
}

if(import.meta.main){
  const check=process.argv[2]==='--check';
  if(!check && (!process.stdout.isTTY || process.argv[2]!=='--start')) throw Error('Start in an interactive terminal');
  const dir=process.env.MATTER_STORAGE_PATH;
  if(!dir) throw Error('Set private storage path');
  const {node,sync}=await createScreen(panel(),dir);
  if(check){
    await node.close();
    console.log('PASS: offline endpoint and panel state');
  }else{
    const codes=await startScreen(node,true);
    if(codes){
      const {manualPairingCode,qrPairingCode}=codes;
      console.log('Add Caribou Screen in Google Home within 10 minutes.');
      console.log(await qr.toString(qrPairingCode,{type:'terminal',small:true}));
      console.log('Private Matter setup code',manualPairingCode);
    }
    console.log('Leave this terminal open. Press Ctrl+C to stop Caribou Matter.');
    let count=-1, busy=false, stopping=false, unhealthy=false;
    const poll=setInterval(async()=>{
      if(stopping || busy) return;
      busy=true;
      try {
        const paired=Object.keys(node.state.commissioning.fabrics).length;
        if(paired!==count){
          if(paired===0 && count>0) return await stop();
          count=paired;
          if(count>0) console.log('Paired Matter networks:',count);
          if(count===1) console.log('For Alexa, use a fresh sharing code from Google Home under Linked Matter apps & services.');
        }
        await sync();
        if(unhealthy) console.log('Screen reporting resumed.');
        unhealthy=false;
      } catch {
        if(!unhealthy) console.error('Waiting for fresh screen status.');
        unhealthy=true;
      } finally {busy=false}
    },2000);
    const timeout=setTimeout(()=>{if(!node.state.commissioning.commissioned) void stop()},600000);
    async function stop(){
      if(stopping) return;
      stopping=true;
      clearInterval(poll);
      clearTimeout(timeout);
      await node.close();
    }
    process.once('SIGINT',stop);
    process.once('SIGTERM',stop);
    process.once('SIGHUP',stop);
  }
}
