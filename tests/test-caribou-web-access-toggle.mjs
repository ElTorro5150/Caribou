// Check the browser controls with a synthetic password and no network or session.
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import {setImmediate as tick} from "node:timers/promises";

const html = fs.readFileSync("steve5150/templates/access_mode.html", "utf8");
const script = fs.readFileSync("steve5150/static/caribou-access-mode.js", "utf8");
assert.match(html, /for="accessModePassword">Access Password:<\/label>/);
assert.match(html, /id="accessModePassword" type="password"/);
assert.match(html, /type="button" id="toggleAccessPassword"[^>]+aria-controls="accessModePassword"[^>]*>Show Password</);
assert.match(html, /type="submit" id="saveAccessMode"/);

function element() {
  const classes = new Set(), events = {};
  return {
    classList: {
      add: key => classes.add(key), remove: key => classes.delete(key),
      contains: key => classes.has(key), toggle: (key,on) => on ? classes.add(key) : classes.delete(key),
    },
    addEventListener(key, fn) { events[key] = fn; },
    fire(key) { return events[key]({preventDefault() {}}); }
  };
}
const elements = Object.fromEntries([...html.matchAll(/id="(\w+)"/g)].map(([, key]) => [key, element()]));
const {accessModePassword: field, toggleAccessPassword: toggle, accessModeForm: form,
       accessModeCard: card, saveAccessMode: save, accessMode: mode} = elements;
field.type = "password";
card.classList.add("hidden");
const lock = elements.lockButton = element();
const system = elements.systemCard = element();
system.classList.add("hidden");
const document = Object.assign(element(), {getElementById: id => elements[id]});
const window = element();
let refresh, configured = false, submitted, finish;
vm.runInNewContext(script, {
  document, window, location: {pathname: "/", search: ""},
  MutationObserver: class {
    constructor(fn) { refresh = fn; }
    observe(target) { assert.equal(target, system); }
  },
  async fetch(url, options) {
    if (url === "/api/me") return {json: async () => ({homeNetwork:false})};
    assert.equal(url, "/api/access-mode");
    if (options.method === "POST") {
      submitted = JSON.parse(options.body);
      return new Promise(resolve => {finish = resolve;});
    }
    return {ok:true, json: async () => ({home:false, configured})};
  }
});
await tick();
const hidden = () => {
  assert.equal(field.type, "password");
  assert.equal(toggle.textContent, "Show Password");
  assert.equal(field.value, "");
};
const fixture = "Demo<9&'!>";
function show() {
  assert.equal(toggle.disabled, false);
  field.value = fixture;
  toggle.fire("click");
  assert.equal(field.type, "text");
  assert.equal(field.value, fixture);
  assert.equal(toggle.textContent, "Hide Password");
}
hidden();
system.classList.remove("hidden");
await refresh();
assert.equal(toggle.disabled, true);
assert.equal(field.disabled, true);
configured = true;
await refresh();
show();
toggle.fire("click");
assert.equal(field.type, "password");
assert.equal(field.value, fixture);
assert.equal(submitted, undefined);

show();
document.hidden = true;
document.fire("visibilitychange");
assert.equal(field.type, "password");
assert.equal(field.value, fixture);
document.hidden = false;
show();
window.fire("pagehide");
hidden();
show();
mode.value = "home";
const pending = form.fire("submit");
hidden();
assert.equal(toggle.disabled, true);
assert.deepEqual(submitted, {home:true, password:fixture});
finish({ok:false, json: async () => ({error:"invalid_password"})});
await pending;
hidden();
assert.equal(save.disabled, false);
show();
lock.fire("click");
hidden();
assert.equal(card.classList.contains("hidden"), true);
await refresh();
show();
system.classList.add("hidden");
await refresh();
hidden();
assert.equal(card.classList.contains("hidden"), true);
assert.equal(toggle.disabled, true);
console.log("PASS CSMP Access Mode visibility, submission, locking and page exit");
