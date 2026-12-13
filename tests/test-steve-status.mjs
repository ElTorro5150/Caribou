import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
const page=JSON.parse(await fs.readFile('scenes/steve-5150-status.json','utf8'));
const menu=JSON.parse(await fs.readFile('scenes/steve-5150-control-menu.json','utf8'));
const script=await fs.readFile('scenes/steve-status.js','utf8');
assert.equal(page.apps.steveStatus.sources['app.js'],script);
const {get}=await import('data:text/javascript;base64,'+Buffer.from(script).toString('base64'));
let fail=false;
globalThis.frameos={fetchJson(url){assert.equal(url,'http://127.0.0.1:5151/internal/frame-status');
  if(fail)throw Error('unavailable');return {network:{addresses:[{interface:'eth0',address:'192.0.2.1<script>'}]},
    photos:42,freeBytes:1073741824,slideshow:'running',uploader:'running',uptimeSeconds:90061,
    backups:{configured:false,label:'Not configured'},build:{source:'1234567',runtime:'abcdef0'},
    pairingToken:'MUST_NOT_DISPLAY',filename:'PRIVATE_PHOTO_NAME'};},
  setNextSleep(seconds){assert.equal(seconds,15);},svg(svg,spec){assert.deepEqual(spec,{width:1024,height:600});return svg;}};
const svg=get({state:{},frame:{width:1024,height:600}},{});
assert(svg.includes('42 photos')&&svg.includes('1.0 GiB free')&&svg.includes('Not configured'));
assert(svg.includes('&lt;script&gt;')&&!svg.includes('<script>'));
assert(!svg.includes('MUST_NOT_DISPLAY')&&!svg.includes('PRIVATE_PHOTO_NAME'));
assert(svg.includes('fill="#0b1020"')&&svg.includes('y="520"'));
fail=true;assert(get({state:{}},{}).includes('Status unavailable'));
function hit(scene,id,x,y){const code=scene.nodes.find(n=>n.id===id).data.codeJS;return Function('context','return '+code)({payload:{x,y}});}
// Every touchscreen pixel has one intended footer action, with no overlap.
for(let y=0;y<600;y++)for(let x=0;x<1024;x++){
 const a=['back','refresh','home'].filter(k=>hit(page,'status-'+k+'-hit',x,y));
 const expected=y>=520&&y<578?[[32,336,'back'],[360,664,'refresh'],[688,992,'home']].filter(([l,r])=>x>=l&&x<r).map(v=>v[2]):[];
 assert.deepEqual(a,expected);
}
assert(hit(menu,'menu-status-hit',100,300));assert(!hit(menu,'menu-direct-hit',100,300));
assert(menu.nodes.some(n=>n.id==='menu-direct-launch'));
assert.equal(menu.nodes.find(n=>n.id==='menu-status-go').data.config.sceneId,page.id);
assert(page.nodes.find(n=>n.id==='status-timeout-code').data.codeJS.includes('>= 60'));
console.log('PASS: native Status content, escaping, fallback, geometry and every footer pixel');
