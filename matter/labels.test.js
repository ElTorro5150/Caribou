// Run without starting a Matter listener or opening a commissioning window.
import test,{after} from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,readFileSync,writeFileSync,readdirSync,rmSync,statSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {connect} from 'node:net';

const dir=mkdtempSync(join(tmpdir(),'caribou-labels-'));
after(()=>rmSync(dir,{recursive:true,force:true}));
process.env.MATTER_STORAGE_PATH=dir;
delete process.env.CARIBOU_PREFERENCES_DIR;
const {deviceNames}=await import('./actions.js');
const {createScreen}=await import('./screen.js');
const {createExtras,serve}=await import('./service.js');
const device={read:()=>({screenAwake:true}),perform(){throw Error('Unexpected action')}};
const file=join(dir,'labels.json');
const rename=(key,name)=>'rename:'+JSON.stringify({key,name});
const socket=process.platform==='win32'?'\\\\.\\pipe\\caribou-labels-'+process.pid:join(dir,'control.sock');
async function request(line){
  const conn=connect(socket);
  conn.write(line+'\n');
  let response='';
  conn.setEncoding('utf8');
  for await(const chunk of conn) response+=chunk;
  return JSON.parse(response);
}

test('Local names persist while paused and unpaired, without granting access',async t=>{
  const stop=await serve({dir,socket,device});
  t.after(stop);
  const original=await request('names');
  assert.deepEqual(original.labels,{screen:'Caribou Screen',extras:'Lou Extras',
    weather:'Lou Weather',calendar:'Lou Calendar',cowbell:'More Cowbell'});
  assert.equal(original.state,'ready');
  assert.equal((await request(rename('screen','  Den Frame  '))).labels.screen,'Den Frame');
  await request('pause');
  const result=await request('rename:{"key":"weather","name":"Caf\\u00e9 Forecast"}');
  assert.equal(result.labels.weather,'Caf\u00e9 Forecast');
  assert.equal(result.state,'paused');
  assert.equal(result.invite,undefined);
  const saved=readFileSync(file,'utf8');
  if(process.platform!=='win32') assert.equal(statSync(file).mode&0o777,0o600);
  for(const invalid of ['rename:{',rename('__proto__','A'),rename('allow-weather','A'),
    rename('screen',null),rename('extras',' dEn  frAMe '),rename('extras','LouCalendar'),
    rename('extras',' x\ny'),rename('calendar',' '),rename('cowbell','A'.repeat(33))]){
    const reply=await request(invalid);
    assert.ok(reply.nameError,invalid);
    assert.deepEqual(reply.labels,result.labels);
    assert.equal(readFileSync(file,'utf8'),saved);
  }
  assert.equal((await request('resume')).state,'ready');
  assert.deepEqual((await request('names')).labels,result.labels);
  assert.deepEqual(await request('status'),{state:'ready',actions:[],controllers:[]});
});

test('Renaming updates both real nodes, retaining IDs, products and permissions after restart',async t=>{
  rmSync(file,{force:true});
  writeFileSync(join(dir,'allow-calendar'),'1');
  const open=async()=>({
    screen:(await createScreen(device,dir)).node,
    extras:(await createExtras(dir,device,'a'.repeat(24))).node
  });
  let nodes=await open();
  const close=async()=>{for(const node of Object.values(nodes)) await node.close()};
  t.after(close);
  const info=(node,k)=>node.parts.get('lou-actions').parts.get(k).state.bridgedDeviceBasicInformation;
  const ids=()=>Object.values(nodes).map(node=>[
    node.id,node.state.basicInformation.serialNumber,node.state.basicInformation.productName,node.state.network.port,
    node.parts.get('screen')?.number,node.parts.get('lou-actions').number,
    ...['weather','calendar','cowbell'].map(k=>[
      node.parts.get('lou-actions').parts.get(k).number,info(node,k).uniqueId,info(node,k).productName])
  ]);
  const before=ids();
  const names={screen:'Gallery',extras:'Gallery Extras',weather:'Forecast',calendar:'Agenda',cowbell:'\u00e9'.repeat(16)};
  for(const [k,name] of Object.entries(names)){
    assert.equal((await deviceNames(dir,rename(k,name),nodes)).labels[k],name);
  }
  function verify(){
    assert.deepEqual(ids(),before);
    for(const [root,node] of Object.entries(nodes)){
      assert.equal(node.state.basicInformation.nodeLabel,names[root]);
      for(const key of ['weather','calendar','cowbell']) assert.equal(info(node,key).nodeLabel,names[key]);
    }
    assert.deepEqual(readdirSync(dir).filter(f=>f.startsWith('allow-')),['allow-calendar']);
  }
  verify();
  const saved=readFileSync(file,'utf8');
  for(const invalid of ['\ud800','x\u0000y','x\u202ey','\u00e9'.repeat(17)]){
    assert.ok((await deviceNames(dir,rename('screen',invalid),nodes)).nameError);
  }
  // Simulate an unavailable second bridge after the primary node was updated.
  assert.ok((await deviceNames(dir,rename('weather','Rain'),{...nodes,extras:{}})).nameError);
  assert.equal(readFileSync(file,'utf8'),saved);
  verify();
  await close();
  nodes=await open();
  verify();
});

test('Unrelated names assigned by a controller survive a local change and restart',async t=>{
  rmSync(file,{force:true});
  let {node}=await createScreen(device,dir);
  t.after(()=>node.close());
  const action=key=>node.parts.get('lou-actions').parts.get(key);
  await node.set({basicInformation:{nodeLabel:'Living Room Alias'}});
  await action('calendar').set({bridgedDeviceBasicInformation:{nodeLabel:'Planner Alias'}});
  const result=await deviceNames(dir,rename('weather','Storms'),{screen:node});
  assert.equal(result.labels.weather,'Storms');
  assert.deepEqual(JSON.parse(readFileSync(file,'utf8')),{weather:'Storms'});
  await node.close();
  ({node}=await createScreen(device,dir));
  assert.equal(node.state.basicInformation.nodeLabel,'Living Room Alias');
  assert.equal(action('calendar').state.bridgedDeviceBasicInformation.nodeLabel,'Planner Alias');
  assert.equal(action('weather').state.bridgedDeviceBasicInformation.nodeLabel,'Storms');
  writeFileSync(file,'{"bad file":');
  assert.ok((await deviceNames(dir,rename('screen','Attempt'),{screen:node})).nameError);
  assert.equal(readFileSync(file,'utf8'),'{"bad file":');
  assert.equal(node.state.basicInformation.nodeLabel,'Living Room Alias');
});

test('Beta 2 overrides survive upgrade and a data restore never imports permissions',async t=>{
  const prefs=mkdtempSync(join(tmpdir(),'caribou-prefs-'));
  process.env.CARIBOU_PREFERENCES_DIR=prefs;
  t.after(()=>{
    delete process.env.CARIBOU_PREFERENCES_DIR;
    rmSync(prefs,{recursive:true,force:true});
  });
  const names=join(prefs,'matter_labels.json');
  const old=JSON.stringify({calendar:'My Planner'});
  writeFileSync(file,old);
  const permissions=()=>readdirSync(dir).filter(f=>f.startsWith('allow-'));
  const before=permissions();
  assert.equal((await deviceNames(dir,'names',{})).labels.calendar,'My Planner');
  await deviceNames(dir,rename('screen','My Frame'),{});
  assert.deepEqual(JSON.parse(readFileSync(names)),{calendar:'My Planner',screen:'My Frame'});
  // Simulate an owner restore before the service restarts.
  writeFileSync(names,JSON.stringify({calendar:'Wall Agenda',weather:'Forecast'}));
  const restored=await deviceNames(dir,'names',{});
  assert.equal(restored.labels.calendar,'Wall Agenda');
  assert.equal(restored.labels.weather,'Forecast');
  writeFileSync(names,JSON.stringify({'allow-weather':true}));
  assert.ok((await deviceNames(dir,'names',{})).nameError);
  assert.equal(readFileSync(file,'utf8'),old);
  assert.deepEqual(permissions(),before);
});
