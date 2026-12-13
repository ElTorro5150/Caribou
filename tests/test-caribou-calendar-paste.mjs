// Offline browser contracts for the public QR shortcut and the private feed editor.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const read = path => readFile("steve5150/" + path, "utf8");
const main = await read("static/steve5150.js");
const index = await read("templates/index.html");
assert.match(index, /id="systemCard"[\s\S]*?if integrations_available[\s\S]*?href="\/integrations"/);
function snippet(start,end) {
  const first = main.indexOf(start);
  const last = main.indexOf(end, first);
  assert(first >= 0 && last > first);
  return main.slice(first,last);
}

async function shortcut(search, auth, {path="/", enabled=true, ok=true}={}) {
  const redirects = [], notices = [];
  const context = vm.createContext({
    history:{replaceState(){}}, window:{location:{pathname:path,search,replace:target=>redirects.push(target)}},
    URLSearchParams, systemCard:{querySelector:selector=>enabled && selector==='a[href="/integrations"]'},
    fetch: async path=>{assert.equal(path,"/api/me");return {ok,json:async()=>({authenticated:auth})};},
    setLocked(){}, showNotice:msg=>notices.push(msg), normalUnlock(){},
  });
  const code = snippet("  const pairingToken =", "  let selectedFiles") +
    snippet("  function setUnlocked(name)", "    if (!photoPage)") + "normalUnlock();}\n" +
    snippet("  async function checkSession()", "  function renderDisplayControl");
  vm.runInContext(code,context);
  await context.checkSession();
  return {redirects,notices,unlock:()=>context.setUnlocked("Example")};
}

const target = "?open=calendar";
const locked = await shortcut(target,false);
assert.deepEqual(locked.redirects,[]);
assert.match(locked.notices[0],/Unlock CSMP/);
locked.unlock();
assert.deepEqual(locked.redirects,["/integrations"]);
assert.deepEqual((await shortcut(target,true)).redirects,["/integrations"]);
for (const [query,opts] of [
  ["",{}],["?open=https://example.org",{}],[target+"&pair=fake",{}],["?pair=fake&open=calendar",{}],
  [target+"&open=other",{}],[target,{path:"/photos"}],[target,{enabled:false}],[target,{ok:false}]
]) assert.deepEqual((await shortcut(query,true,opts)).redirects,[]);

const html=await read("templates/integrations.html");
const js=await read("static/caribou-integrations.js");
assert.match(html,/id="feed" type="password"[^>]*autocomplete="off"/);
class Control {
  children=[]; listeners={}; value=""; textContent="";
  addEventListener(kind,cb){this.listeners[kind]=cb;}
  setAttribute(k,v){this[k]=v;}
  trigger(kind){return this.listeners[kind]({target:this,preventDefault(){}});}
  append(child){this.children.push(child);}
  replaceChildren(){this.children=[];}
  focus(){this.focused=true;}
  select(){this.selected=true;}
}
const dom=Object.fromEntries(Array.from(html.matchAll(/id="([^"]+)"/g),m=>[m[1],new Control()]));
dom.provider.value="google";
dom.feed.type="password";
const doc=Object.assign(new Control(),{createElement:()=>new Control(),getElementById:id=>dom[id]});
const win=new Control();
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const posts=[];
let links={},httpCode=200,clipboard="",reads=0;
const google="https://calendar.google.com/calendar/ical/example/private-fixture/basic.ics";
const outlook="https://outlook.office365.com/owa/calendar/example/private-fixture/calendar.ics";
const navigator={clipboard:{async readText(){reads++;return clipboard;}}};
const fetch=async (path,opts)=>{
  assert.equal(path,"/api/integrations");
  if(opts) posts.push(JSON.parse(opts.body));
  return {status:httpCode,ok:httpCode===200,json:async()=>({calendar:links,voice:false})};
};
vm.runInNewContext(js,{window:win,document:doc,URL,navigator,FormData,fetch});
await tick();
assert.equal(reads,0);
clipboard="  "+google+"  ";
await dom["paste-link"].trigger("click");
assert.equal(reads,1);
assert.equal(dom.feed.value,google);
assert.equal(dom.feed.type,"password");
assert.match(dom["feed-message"].textContent,/format looks right/);
assert.equal(posts.length,0);
dom["show-link"].trigger("click");
assert.equal(dom.feed.type,"text");
doc.hidden=true;
doc.trigger("visibilitychange");
doc.hidden=false;
assert.equal(dom.feed.type,"password");
links={google:{status:"waiting"}};
await dom.subscribe.trigger("submit");
assert.deepEqual(posts,[{action:"calendar-connect",provider:"google",url:google}]);
assert.equal(dom.feed.value,"");
assert.ok(dom["show-link"].disabled);
assert.match(dom["feed-message"].textContent,/five minutes/);
assert.match(dom["calendar-sources"].children[0].textContent,/Waiting/);
links.google.status="ready";
await dom["refresh-links"].trigger("click");
assert.match(dom["calendar-sources"].children[0].textContent,/Ready/);
assert.equal(posts.length,1);

navigator.clipboard=null;
await dom["paste-link"].trigger("click");
assert.ok(dom.feed.focused && dom.feed.selected);
assert.match(dom["feed-message"].textContent,/Ctrl\+V/);
for(const bad of ["private-fixture","http://example.org/f.ics",google+"#x",google+"?"+ "a".repeat(2049),
                   google.replace("/ical/","/embed/"),google.replace(".com/",".com.example.org/"),outlook]){
  dom.feed.value=bad;
  dom.feed.trigger("input");
  assert.equal(dom.feed["aria-invalid"],"true");
  await dom.subscribe.trigger("submit");
  assert.equal(posts.length,1);
}
assert.match(dom["feed-message"].textContent,/Change Provider to Outlook/);
dom.provider.value="outlook";
dom.provider.trigger("change");
assert.equal(dom.feed["aria-invalid"],"false");
httpCode=401;
await dom.subscribe.trigger("submit");
assert.match(dom["feed-message"].textContent,/unlock/i);
assert.equal(dom.feed.value,outlook);
assert.equal(dom.feed.type,"password");
assert.ok(!dom["connect-link"].disabled);
win.trigger("pagehide");
assert.equal(dom.feed.value,"");
for(const element of Object.values(dom)){
  assert.doesNotMatch(element.textContent,/private-fixture/);
  for(const child of element.children)assert.doesNotMatch(child.textContent,/private-fixture/);
}
console.log("PASS authenticated calendar shortcut, paste and fallback, masking, validation, sync status and expired session");
