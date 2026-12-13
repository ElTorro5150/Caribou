// Local control belongs to the frame menu. No web route or TCP management port.
import {createServer} from 'node:net';
import {existsSync, mkdirSync, writeFileSync, rmSync} from 'node:fs';
import {join} from 'node:path';
import {performance} from 'node:perf_hooks';
import qr from 'qrcode';
import {createScreen,startScreen} from './screen.js';
import {ServerNode} from '@matter/main';
import {randomBytes} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {addActions,configure,deviceNames,enabled} from './actions.js';
import {panel} from './panel.js';

export function ecosystems(fabrics) {
  // iOS may create a Keychain record before adding the Google controller.
  // That record does not mean that Apple Home has been set up.
  const names=new Map([[0x6006,'Google Home'],[0x1217,'Amazon Alexa'],[0x1349,'Apple Home']]);
  return [...new Set(Object.values(fabrics).filter(f=>f.rootVendorId!==0x1384)
    .map(f=>names.get(f.rootVendorId)??'Other Matter controller'))];
}

export function pairingView(codes, seconds) {
  const {size,data}=qr.create(codes.qrPairingCode).modules;
  return {seconds,code:codes.manualPairingCode,
    matrix:Array.from({length:size},(_,i)=>Array.from(data.slice(i*size,(i+1)*size)))};
}

export async function createExtras(dir,device,serial){
  const node=await ServerNode.create({id:'louextras',commissioning:{enabled:false},network:{port:5554},
    productDescription:{name:'Lou Extras',deviceType:14},
    basicInformation:{vendorName:'Caribou Lab',vendorId:0xfff1,productName:'Lou Extras',
      productId:0x8000,serialNumber:serial,nodeLabel:'Lou Extras'}});
  try{
    return {node,sync:await addActions(node,dir,device,serial,'extras')};
  }catch(e){
    await node.close();
    throw e;
  }
}

export async function serve({dir,socket,device,windowMs=300000}){
  const pausedFile=join(dir,'paused');
  mkdirSync(dir,{recursive:true,mode:0o700});
  let active, invitation, deadline=0, paired=false, names=[], queue=Promise.resolve();
  let starting=false, stopped=false, paused=existsSync(pausedFile), failed=false;
  let initialized=paused;
  function serial(task){
    const result=queue.then(task);
    queue=result.catch(()=>{});
    return result;
  }
  // Some controllers stop at the first plug. Give those controllers a
  // bridge-only node with its own identity, sharing only the opt-in flags.
  let extras, extraInvite, extraDeadline=0, retryAt=0;
  const extraSerial=join(dir,'extras-serial');
  async function closeExtras(){
    extraInvite=undefined;
    const current=extras;
    extras=undefined;
    if(current) await current.node.close();
  }
  async function bridge(request=false){
    if(!paired || paused || stopped) return closeExtras();
    if(!extras && !request && (!existsSync(extraSerial)||performance.now()<retryAt)) return;
    try{
      if(!extras){
        if(!existsSync(extraSerial)) writeFileSync(extraSerial,randomBytes(12).toString('hex'),{flag:'wx',mode:0o600});
        const serial=readFileSync(extraSerial,'ascii');
        if(!/^[a-f0-9]{24}$/.test(serial)) throw Error('Invalid serial');
        extras=await createExtras(dir,device,serial);
        const {node}=extras;
        if(!node.state.commissioning.commissioned&&!request){
          retryAt=Infinity;
          return closeExtras();
        }
        extraInvite=await startScreen(node,request);
        retryAt=0;
        if(extraInvite) extraDeadline=performance.now()+windowMs;
      }
      if(extras.node.state.commissioning.commissioned) extraInvite=undefined;
      else if(!extraInvite || performance.now()>=extraDeadline){
        retryAt=Infinity;
        return closeExtras();
      }
      await extras.sync();
    }catch{
      retryAt=performance.now()+30000;
      await closeExtras();
      if(request) throw Error('Bridge unavailable');
    }
  }
  async function close(){
    await closeExtras();
    invitation=undefined;
    if(active){
      await active.node.close();
      active=undefined;
    }
  }
  function inspect(){
    const c=active.node.state.commissioning;
    paired=c.commissioned;
    names=ecosystems(c.fabrics);
    if(paired) invitation=undefined;
  }
  async function open(pair=false){
    if(active || paused) return;
    device.read();
    starting=true;
    try{
      active=await createScreen(device,dir);
      inspect();
      if(!paired && !pair){
        await close();
        failed=false;
        return;
      }
      invitation=await startScreen(active.node,pair);
      if(invitation) deadline=performance.now()+windowMs;
      inspect();
      failed=false;
    }catch(e){
      await close();
      throw e;
    }finally{starting=false}
  }
  async function tick(){
    if(!active || stopped) return;
    inspect();
    if(!paired && (!invitation || performance.now()>=deadline)) return close();
    await active.sync();
    await bridge();
    failed=false;
  }
  async function command(op){
    if(stopped) throw Error();
    const naming=op==='names' || op.startsWith('rename:');
    if(!naming && op.includes(':')) configure(dir,op);
    if(op==='pause'){
      writeFileSync(pausedFile,'paused\n',{mode:0o600,flush:true});
      paused=true;
      await close();
    }else if(op==='resume'){
      rmSync(pausedFile,{force:true});
      paused=false;
      // The scheduler may be restarting during an upgrade. Retry until ready.
      initialized=false;
      await open();
      initialized=true;
    }else if(op==='extras' && paired && active && !paused){
      await bridge(true);
    }else if(op==='cancel' && extraInvite){
      if(!extras.node.state.commissioning.commissioned){
        retryAt=Infinity;
        await closeExtras();
      }
    }else if(op==='pair' && !paused && !active){
      await open(true);
    }else if(op==='cancel' && active && invitation){
      inspect();
      if(!paired) await close();
    }
    if(active && !naming) await tick();
    const state=paused?'paused':failed?'waiting':paired?'paired':invitation?'pairing':'ready';
    const result={state,actions:enabled(dir),controllers:paused?[]:names};
    if(naming) Object.assign(result,await deviceNames(dir,op,{screen:active?.node,extras:extras?.node}));
    if(invitation && (op==='pair' || op==='view')){
      result.invite=pairingView(invitation,Math.max(1,Math.ceil((deadline-performance.now())/1000)));
    }
    if(extras?.node.state.commissioning.commissioned) result.extraPaired=true;
    if(extraInvite && (naming || ['extras','view','status'].includes(op))){
      result.state='pairing';
      result.extras=true;
      if(op==='view'||op==='extras')result.invite=pairingView(extraInvite,Math.max(1,Math.ceil((extraDeadline-performance.now())/1000)));
    }
    return result;
  }
  const server=createServer(conn=>{
    conn.on('error',()=>{});
    conn.setTimeout(4500,()=>conn.destroy());
    let line='';
    // Only printable ASCII on the wire. JSON escapes carry non-ASCII text.
    conn.setEncoding('latin1');
    conn.on('data',chunk=>{
      line+=chunk;
      if(line.length>512) return conn.destroy();
      if(!line.includes('\n')) return;
      conn.pause();
      if(!/^[ -~]+\r?\n$/.test(line)) return conn.destroy();
      const op=line.trim();
      if(!op.startsWith('rename:') && !/^(allow|deny):(weather|calendar|cowbell)$/.test(op) &&
          !['status','names','extras','view','pair','cancel','pause','resume'].includes(op)) return conn.destroy();
      serial(()=>command(op)).then(data=>conn.end(JSON.stringify(data)+'\n'),
        ()=>conn.end('{"state":"waiting","controllers":[]}\n'));
    });
  });
  server.maxConnections=6;
  rmSync(socket,{force:true});
  await new Promise((ok,fail)=>{server.once('error',fail);server.listen(socket,ok)});
  async function cycle(){
    if(stopped || starting) return;
    await serial(async()=>{
      if(!initialized){await open(); initialized=true}
      await tick();
    }).catch(()=>{failed=true});
  }
  await cycle();
  const timer=setInterval(cycle,2000);
  return async()=>{
    stopped=true;
    clearInterval(timer);
    server.close();
    await serial(close);
  };
}

if(import.meta.main){
  process.umask(0o077);
  const stop=await serve({dir:process.env.MATTER_STORAGE_PATH,
    socket:'/run/caribou-matter/control.sock',device:panel()});
  process.once('SIGTERM',stop);
  process.once('SIGINT',stop);
}
