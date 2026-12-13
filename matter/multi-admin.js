// Exercise real Matter commissioning with two independent controller identities.
// Run ONLY inside a private Linux network namespace. No hardware display access.
import {networkInterfaces} from 'node:os';
import {mkdtempSync,rmSync} from 'node:fs';
import assert from 'node:assert/strict';
import {setTimeout as wait} from 'node:timers/promises';
assert.deepEqual(Object.keys(networkInterfaces()).sort(),['lab0','lo']);
const dir=mkdtempSync('/tmp/caribou-test-');
process.env.MATTER_STORAGE_PATH=dir;
const {createScreen,startScreen}=await import('./screen.js');
const {ServerNode,Seconds,FabricId,ControllerBehavior}=await import('@matter/main');
const {OnOffClient}=await import('@matter/main/behaviors/on-off');
const nodes=[];
async function controller(n){
  const id='controller-'+n;
  const c=await ServerNode.create(ServerNode.RootEndpointWithoutGroupcast.with(ControllerBehavior),{
    id,network:{port:5540+n},commissioning:{enabled:false},
    controller:{adminFabricId:FabricId(n),adminFabricLabel:id}
  });
  nodes.push(c);
  await c.start();
  return c;
}
let on=false;
const device={read:()=>({screenAwake:on}),command:async value=>{on=value}};
try{
  const {node,screen,sync}=await createScreen(device,dir);
  nodes.push(node);
  const codes=await startScreen(node,true);
  assert.equal(node.state.network.port,5540);
  assert.equal(screen.number,1);
  assert.equal(screen.type.deviceType,0x10a);
  console.log('PASS: endpoint 1, On/Off Plug-in Unit, port 5540');
  const a=await controller(1);
  const b=await controller(2);
  const first=await a.peers.commission({pairingCode:codes.manualPairingCode,timeout:Seconds(14)});
  console.log('PASS: first controller paired');
  const share=await first.openEnhancedCommissioningWindow(Seconds(180));
  assert.notEqual(share.manualPairingCode,codes.manualPairingCode);
  const second=await b.peers.commission({pairingCode:share.manualPairingCode,timeout:Seconds(14)});
  assert.equal(Object.keys(node.state.commissioning.fabrics).length,2);
  console.log('PASS: second controller paired through temporary code');
  async function power(peer,value){
    const endpoint=peer.parts.get(1);
    await endpoint.act(agent=>value?agent.get(OnOffClient).on():agent.get(OnOffClient).off());
    assert.equal(on,value);
  }
  const hits=[];
  let view;
  device.view=()=>view;
  device.perform=async (k,on=true)=>{
    if(k==='calendar')view=on?'51505150-5150-4515-8515-43414c454e44':undefined;
    hits.push(on?k:'close-'+k);
  };
  const {configure}=await import('./actions.js');
  async function trigger(peer,n){
    const ep=peer.parts.get(2).parts.get(n);
    await ep.act(agent=>agent.get(OnOffClient).on());
  }
  await trigger(first,3);
  assert.deepEqual(hits,[]);
  for(const [n,k] of ['weather','calendar','cowbell'].entries()){
    configure(dir,'allow:'+k);
    await trigger(n===1?second:first,n+3);
  }
  assert.deepEqual(hits,['weather','calendar','cowbell']);
  console.log('PASS: opt-in actions controlled through both fabrics');
  await power(first,true);
  await power(second,false);
  console.log('PASS: both controllers operated simulated screen');
  async function observed(value) {
    const read=peer=>peer.parts.get(1).state.onOff?.onOff;
    for(let i=0;i<80;i++){
      if(read(first)===value && read(second)===value) return;
      await wait(100);
    }
    assert.deepEqual([read(first),read(second)],[value,value]);
  }
  await observed(false);
  on=true;
  await sync();
  await observed(true);
  console.log('PASS: both subscribers saw simulated touch wake');
  await node.close();
  nodes.shift();
  const restarted=await createScreen(device,dir);
  nodes.push(restarted.node);
  assert.equal(await startScreen(restarted.node,true),undefined);
  assert.equal(Object.keys(restarted.node.state.commissioning.fabrics).length,2);
  assert.equal(restarted.screen.number,1);
  await power(second,false);
  await power(first,true);
  console.log('PASS: both controllers retained control across server restart');
  await second.decommission();
  assert.equal(Object.keys(restarted.node.state.commissioning.fabrics).length,1);
  await power(first,false);
  console.log('PASS: removing second controller preserved first controller');
  await restarted.node.close();
  nodes.pop();
  const {serve}=await import('./service.js');
  const {createConnection}=await import('node:net');
  const socket=dir+'/control.sock';
  function send(op){
    return new Promise((resolve,reject)=>{
      const c=createConnection(socket,()=>c.write(op+'\n'));
      let reply='';
      c.on('error',reject);
      c.on('data',data=>reply+=data);
      c.on('end',()=>resolve(JSON.parse(reply)));
    });
  }
  let stop=await serve({dir,socket,device});
  try{
    assert.equal((await send('status')).state,'paired');
    assert.equal((await send('pair')).invite,undefined);
    await power(first,true);
    assert.equal((await send('pause')).state,'paused');
    await stop();
    stop=await serve({dir,socket,device});
    assert.equal((await send('pair')).state,'paused');
    const read=device.read;
    device.read=()=>{throw Error('display starting')};
    assert.equal((await send('resume')).state,'waiting');
    device.read=read;
    await wait(2600);
    assert.equal((await send('status')).state,'paired');
    await power(first,false);
    console.log('PASS: service adopted saved network, pause survived restart, resume restored control');
    const hub=await send('extras');
    assert.ok(hub.extras && hub.invite?.code.length===11);
    assert.equal((await send('status')).invite,undefined);
    assert.equal((await send('names')).invite,undefined);
    assert.equal((await send('cancel')).state,'paired');
    const retry=await send('extras');
    const third=await b.peers.commission({pairingCode:retry.invite.code,timeout:Seconds(15)});
    assert.equal((await send('status')).extraPaired,true);
    const earlier=await send('names');
    const labels={screen:'Photo Frame',extras:'Action Hub',weather:'Forecast',calendar:'Agenda',cowbell:'Bell'};
    for(const [key,name] of Object.entries(labels)){
      const reply=await send('rename:'+JSON.stringify({key,name}));
      assert.equal(reply.nameError,undefined);
      assert.equal(reply.labels[key],name);
      assert.equal(reply.state,'paired');
      assert.equal(reply.extraPaired,true);
      assert.deepEqual(reply.controllers,earlier.controllers);
      assert.deepEqual(reply.actions,earlier.actions);
      assert.equal(reply.invite,undefined);
    }
    await power(first,false);
    await power(first,true);
    const testBridge=async()=>{
      const before=hits.length;
      await third.parts.get(1).parts.get(3).act(agent=>agent.get(OnOffClient).on());
      assert.equal(hits.length,before+1);
      assert.equal(hits.at(-1),'calendar');
      await third.parts.get(1).parts.get(3).act(agent=>agent.get(OnOffClient).off());
      assert.equal(hits.at(-1),'close-calendar');
      assert.equal(view,undefined);
    };
    await testBridge();
    await send('pause');
    await wait(2100);
    assert.equal((await send('resume')).extraPaired,true);
    await testBridge();
    await stop();
    stop=await serve({dir,socket,device});
    assert.equal((await send('status')).extraPaired,true);
    assert.deepEqual((await send('names')).labels,labels);
    await power(first,true);
    await testBridge();
    console.log('PASS: bridge-only pairing, cancellation, renaming, pause, resume and restart');
    await third.decommission();
    await first.decommission();
    await wait(2500);
    assert.equal((await send('status')).state,'ready');
    await stop();
    device.read=()=>{throw Error('display starting')};
    stop=await serve({dir,socket,device});
    assert.equal((await send('status')).state,'waiting');
    device.read=read;
    await wait(2600);
    assert.equal((await send('status')).state,'ready');
    console.log('PASS: delayed display readiness after paired resume and unpaired boot');
    const request=await send('pair');
    assert.equal(request.state,'pairing');
    assert.ok(request.invite.code.length===11 && request.invite.matrix.length>20);
    assert.equal((await send('status')).invite,undefined);
    assert.equal((await send('names')).invite,undefined);
    assert.equal((await send('cancel')).state,'ready');
    console.log('PASS: explicit pairing only, private QR and cancellation');
  }finally{await stop()}
}finally{
  for(const n of nodes.reverse()) await n.close();
  rmSync(dir,{recursive:true,force:true});
}
