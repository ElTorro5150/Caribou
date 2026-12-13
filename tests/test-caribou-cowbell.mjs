// Test the frame renderer directly, or pass the path to the packaged scenes.json.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';

const source = process.argv[2]
  ? JSON.parse(readFileSync(process.argv[2])).find(scene=>scene.name==='Caribou Settings')
      .apps.steveLocalView.sources['app.js']
  : execFileSync(process.env.PYTHON || (process.platform==='win32' ? 'python' : 'python3'),
      ['-I','-B','-X','utf8','-c',
       "import runpy; print(runpy.run_path('image/orange-pi-4-pro/build-touch-menu.py')['SETTINGS_VIEW'])"],
      {encoding:'utf8'});
const {get}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
const about={step:'about',stayOpen:true,title:'Caribou?',story:[[48,651,'More cowbell.','final']],
             buttons:[[32,696,294,64,'Back to Settings']]};
const state={};
let clock=50000, wake, requests=0;
Date.now=()=>clock;
globalThis.frameos={
  setState(k,v){state[k]=v},
  svg(s){return s},
  setNextSleep(seconds){wake=seconds},
  httpRequest(){requests++;return {status:200,body:JSON.stringify(about)}}
};
function render(at, response){
  clock=at;
  wake=null;
  if(response) state.steveLocalResponse=response;
  const svg=get({state});
  assert.equal(state.steveLocalResponse,null);
  return svg;
}
const swing=/<g transform="matrix\(([^)]+)\)">/;
const flourish='M1022 540L1003 519';
const idle=render(clock,about);
assert.match(idle,/More cowbell\./);
assert.doesNotMatch(idle,swing);
assert.equal(wake,null);
for(const [cue,duration,angle] of [['ring',740,.245],['quote',1250,.49]]){
  const start=clock+1000;
  const first=render(start,{...about,bellCue:cue});
  assert.equal(wake,.04);
  assert.equal(first.includes(flourish),cue==='quote');
  const [a,b,c,d,e,f]=first.match(swing)[1].split(' ').map(Number);
  assert.ok(Math.abs(Math.atan2(b,a)-angle)<.0001);
  assert.ok(Math.abs(a*1108+c*533+e-1108)<.01 && Math.abs(b*1108+d*533+f-533)<.01);
  const next=render(start+80);
  assert.notEqual(next,first);
  assert.equal(state.caribouBell.start,start);
  // A quiet tap during animation must not restart it or stop it.
  assert.match(render(start+180,about),swing);
  assert.equal(state.caribouBell.start,start);
  assert.match(render(start+duration-1),swing);
  assert.equal(wake,.04);
  assert.equal(render(start+duration),idle);
  assert.equal(state.caribouBell,null);
  assert.equal(wake,null);
  assert.equal(requests,0);
}
render(clock+1000,{...about,bellCue:'quote'});
const left=render(clock+80,{step:'settings',title:'Settings',buttons:[]});
assert.doesNotMatch(left,swing);
assert.equal(state.caribouBell,null);
assert.equal(render(clock+20,about),idle);
assert.equal(wake,null);
assert.equal(requests,0);
// No cue from cached pages after clock reversal or on later normal status polls.
render(clock+30,{...about,bellCue:'ring'});
assert.equal(render(clock-1),idle);
assert.equal(state.caribouBell,null);
assert.equal(render(clock+500),idle);
assert.equal(requests,1);
assert.equal(wake,null);
console.log('PASS Settings bell, pivot, flourish, cached frames, expiry at 740/1250 ms, exit and clock reversal');
