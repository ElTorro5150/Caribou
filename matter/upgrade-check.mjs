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
  // Use a temporary, power-only variant of the current server. Relative imports
  // resolve in a disposable test copy beside the installed dependencies.
  const orig=await import('./legacy.js');
  const {node,screen}=await orig.createScreen(device,dir);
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
  await power(first,true);
  await power(second,false);
  await node.close();nodes.pop();
  const upgraded=await createScreen(device,dir);nodes.push(upgraded.node);
  assert.equal(await startScreen(upgraded.node,false),undefined);
  await power(first,true);await power(second,false);
  console.log('PASS: original power service preserved on both controllers');
  const hits=[];
  device.perform=async k=>hits.push(k);
  const {configure}=await import('./actions.js');
  for(const k of ['weather','calendar','cowbell'])configure(dir,'allow:'+k);
  for(const [i,peer] of [first,second].entries()){
    for(let t=0;t<40&&!peer.parts.get(2)?.parts.get(4);t++)await wait(250);
    const ep=peer.parts.get(2)?.parts.get(4);
    if(!ep)throw Error('Controller cached endpoint list '+i);
    await ep.act(a=>a.get(OnOffClient).on());
    assert.equal(hits.length,i+1);await upgraded.sync();await wait(2100);
    console.log('PASS: controller',i+1,'recognized new calendar after upgrade');
  }
}catch(err){console.error('Error: '+err.name);process.exitCode=1}finally{
 for(const n of nodes.reverse())await n.close();
 rmSync(dir,{recursive:true,force:true});
}
process.exit(process.exitCode || 0);
