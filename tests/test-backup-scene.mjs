import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
const page=JSON.parse(await fs.readFile('scenes/steve-5150-backup.json','utf8'));
const menu=JSON.parse(await fs.readFile('scenes/steve-5150-control-menu.json','utf8'));
const script=await fs.readFile('scenes/steve-backup.js','utf8');
assert.equal(page.apps.steveStatus.sources['app.js'],script);
const {get}=await import('data:text/javascript;base64,'+Buffer.from(script).toString('base64'));
let panel={available:true,enrolled:true,state:'ready',message:'Drive ready',last:{label:'Nov 16, 2026 03:00 PM',photoCount:23}};
let free=1073741824,writes=[];
globalThis.frameos={fetchJson:url=>{assert.equal(url,'http://127.0.0.1:5151/internal/frame-status');return {backupPanel:panel,freeBytes:free,pairingToken:'NEVER_DISPLAY'};},
  writeAsset:(path,encoded)=>{assert.equal(path,'.steve-control/backup-request');writes.push(Buffer.from(encoded,'base64').toString());return true;},
  log:()=>{},setNextSleep:n=>assert.equal(n,5),svg:(s,size)=>{assert.deepEqual(size,{width:1024,height:600});return s;}};
assert(get({state:{}},{}).includes('23 photos'));
assert(!get({state:{}},{}).includes('NEVER_DISPLAY'));
async function run(name){const {run}=await import('data:text/javascript;base64,'+Buffer.from(page.apps[name].sources['app.js']).toString('base64'));run({state:{}},{});}
await run('steveBackupNow');assert.deepEqual(writes,['backup\n']);writes=[];
panel.state='working';await run('steveBackupNow');assert.deepEqual(writes,[]);
panel={...panel,state:'preview',preview:{label:'Synthetic <unsafe>',photoCount:23}};
assert(get({state:{}},{}).includes('Confirm Restore'));assert(get({state:{}},{}).includes('&lt;unsafe&gt;'));
await run('steveBackupRestore');assert.deepEqual(writes,['restore\n']);writes=[];
await run('steveBackupRefresh');assert.deepEqual(writes,['cancel\n']);writes=[];
free=100;assert(get({state:{}},{}).includes('Leave photos in place'));
await run('steveBackupNow');assert.deepEqual(writes,[]);
const code=(scene,id)=>Function('context','return '+scene.nodes.find(n=>n.id===id).data.codeJS);
const ids=['backup-hit','restore-hit','status-back-hit','status-refresh-hit','status-home-hit'];
const functions=ids.map(id=>code(page,id));
for(let y=0;y<600;y++)for(let x=0;x<1024;x++){
  const actual=functions.map((f,i)=>f({payload:{x,y}})?ids[i]:null).filter(Boolean);
  let expected=[];
  if(y>=384&&y<480)expected=x>=32&&x<500?['backup-hit']:x>=524&&x<992?['restore-hit']:[];
  if(y>=520&&y<578)expected=x>=32&&x<336?['status-back-hit']:x>=360&&x<664?['status-refresh-hit']:x>=688&&x<992?['status-home-hit']:[];
  assert.deepEqual(actual,expected);
}
assert(code(menu,'menu-backup-hit')({payload:{x:750,y:500}}));
assert(!code(menu,'menu-direct-hit')({payload:{x:750,y:500}}));
assert(code(menu,'menu-direct-hit')({payload:{x:200,y:500}}));
console.log('PASS: native backup preview/confirmation, fixed requests, busy/low-space refusal, escaping and every touch pixel');
