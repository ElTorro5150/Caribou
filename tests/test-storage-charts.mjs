import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import vm from 'node:vm';
const script=await fs.readFile('scenes/steve-storage.js','utf8');
const {get}=await import('data:text/javascript;base64,'+Buffer.from(script).toString('base64'));
const drives=Array.from({length:6},(_,i)=>({id:String(i),label:i===0?'Onboard <unsafe>':`Drive ${i}`,state:'mounted',totalBytes:100,usedBytes:i===1?0:60,freeBytes:i===1?100:40}));
let inventory={available:true,drives};
globalThis.frameos={fetchJson:()=>({drives:inventory}),setNextSleep:n=>assert.equal(n,15),svg:(svg,spec)=>{assert.deepEqual(spec,{width:1024,height:600});return svg;}};
let svg=get({state:{storagePage:0}},{});
assert(svg.includes('Onboard &lt;unsafe&gt;')&&!svg.includes('<unsafe>'));
assert(svg.includes('Page 1 of 2')&&svg.includes('60.0%')&&svg.includes('100.0%'));
assert(!svg.includes('Drive 4'));
svg=get({state:{storagePage:1}},{});assert(svg.includes('Drive 5')&&!svg.includes('Onboard'));
inventory={available:true,drives:[{label:'USB',state:'unmounted'},{label:'External',state:'disconnected'}]};
svg=get({state:{}},{});assert(svg.includes('Connected, not mounted')&&svg.includes('Not connected')&&!svg.includes('<circle'));
inventory=null;assert(get({state:{}},{}).includes('Storage information unavailable'));
class Element {
  constructor(name){this.name=name;this.children=[];this.attributes={};this.textContent='';}
  append(...children){this.children.push(...children);}
  replaceChildren(){this.children=[];this.textContent='';}
  setAttribute(k,v){this.attributes[k]=String(v);}
}
const browser={window:{},document:{createElement:n=>new Element(n),createElementNS:(_,n)=>new Element(n)}};
vm.runInNewContext(await fs.readFile('steve5150/static/storage-charts.js','utf8'),browser);
const container=new Element('div');
browser.window.renderSteveStorage(container,{available:true,drives:[drives[0],{label:'unmounted',state:'unmounted'}]});
assert.equal(container.children.length,2);
assert.equal(container.children[0].children[0].textContent,'Onboard <unsafe>');
assert(container.children[0].children[1].attributes['aria-label'].includes('Used'));
assert(container.children[1].children[1].textContent.includes('not mounted'));
browser.window.renderSteveStorage(container,{available:true,drives:[{...drives[0],freeBytes:null}]});
assert(!container.children[0].children.some(c=>c.name==='svg'));
browser.window.renderSteveStorage(container,null);assert(container.textContent.includes('unavailable'));
console.log('PASS: native pagination, empty/full pies, escaping, missing/disconnected mounts and accessible SSMP charts');
