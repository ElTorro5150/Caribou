// Local control belongs to the frame menu. No web route or TCP management port.
import {createServer} from 'node:net';
import {existsSync, mkdirSync, writeFileSync, rmSync} from 'node:fs';
import {join} from 'node:path';
import {performance} from 'node:perf_hooks';
import qr from 'qrcode';
import {createScreen,startScreen} from './screen.js';
import {configure,enabled} from './actions.js';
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
  async function close(){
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
    failed=false;
  }
  async function command(op){
    if(stopped) throw Error();
    if(op.includes(':')) configure(dir,op);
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
    }else if(op==='pair' && !paused && !active){
      await open(true);
    }else if(op==='cancel' && active && invitation){
      inspect();
      if(!paired) await close();
    }
    if(active) await tick();
    const state=paused?'paused':failed?'waiting':paired?'paired':invitation?'pairing':'ready';
    const result={state,actions:enabled(dir),controllers:paused?[]:names};
    if(invitation && (op==='pair' || op==='view')){
      result.invite=pairingView(invitation,Math.max(1,Math.ceil((deadline-performance.now())/1000)));
    }
    return result;
  }
  const server=createServer(conn=>{
    conn.on('error',()=>{});
    conn.setTimeout(4500,()=>conn.destroy());
    let line='';
    conn.setEncoding('ascii');
    conn.on('data',chunk=>{
      line+=chunk;
      if(line.length>16) return conn.destroy();
      if(!line.includes('\n')) return;
      conn.pause();
      const op=line.trim();
      if(!/^(allow|deny):(weather|calendar|cowbell)$/.test(op) && !['status','view','pair','cancel','pause','resume'].includes(op)) return conn.destroy();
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
