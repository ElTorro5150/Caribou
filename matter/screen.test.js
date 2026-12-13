import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,writeFileSync,readFileSync,existsSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {panel} from './panel.js';
const dir=mkdtempSync(tmpdir()+'/caribou-');
process.env.MATTER_STORAGE_PATH=dir;
const {createScreen}=await import('./screen.js');
const status=dir+'/status', file=dir+'/display_control.json';
const save=(path,data)=>writeFileSync(path,JSON.stringify(data));
const state={updatedAt:Math.floor(Date.now()/1000),bootId:'test',capabilityVersion:2,applied:true,screenAwake:false,timezone:'America/Chicago'};
const device=panel({boot:'test',status,dir});
test('Reject stale and unknown states',async()=>{
  for(const patch of [{updatedAt:state.updatedAt-151},{updatedAt:state.updatedAt+300},{updatedAt:null},{bootId:'old'},{screenAwake:null},{localRecoveryActive:true},{applied:false}]){
    save(status,{...state,...patch});
    await assert.rejects(device.command(true));
  }
  assert.ok(!existsSync(file));
});
test('Read HDMI when the scheduler leaves power unchanged',()=>{
  const dpms=dir+'/dpms';
  const automatic=panel({boot:'test',status,dir,dpms});
  save(status,{...state,mode:'auto',screenAwake:null});
  for(const value of ['On','Off']){
    writeFileSync(dpms,value);
    assert.equal(automatic.read().screenAwake,value==='On');
  }
  writeFileSync(dpms,'unknown');
  assert.throws(()=>automatic.read());
});
test('Command, confirmed display state, external wake and no feedback loop',async t=>{
  save(status,state);
  save(dir+'/display_schedule.json',{enabled:true,wakeTime:'07:30',sleepTime:'19:30',timezone:state.timezone});
  const {node,screen,sync,Power}=await createScreen(device,dir);
  t.after(()=>node.close());
  assert.equal(node.state.commissioning.enabled,false);
  assert.equal(screen.state.onOff.onOff,false);
  assert.ok(!existsSync(file));
  for(const on of [true,false]){
    const done=screen.act(agent=>on?agent.get(Power).on():agent.get(Power).off());
    await new Promise(r=>setTimeout(r,50));
    const request=JSON.parse(readFileSync(file));
    assert.equal(request.mode,on?'awake':'asleep');
    save(status,{...state,screenAwake:on,requestId:request.requestId});
    await done;
    assert.equal(screen.state.onOff.onOff,on);
  }
  const last=readFileSync(file,'utf8');
  save(status,{...state,screenAwake:true});
  await sync();
  assert.equal(screen.state.onOff.onOff,true);
  assert.equal(last,readFileSync(file,'utf8'));
});
