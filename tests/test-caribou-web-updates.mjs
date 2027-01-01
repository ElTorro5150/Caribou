// Exercise the read-only Security & Updates panel without a device or a session.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const script = readFileSync("steve5150/static/steve5150.js", "utf8");
const html = readFileSync("steve5150/templates/index.html", "utf8");
const css = readFileSync("steve5150/static/steve5150.css", "utf8");
new vm.Script(script);
const fragment = script.slice(script.indexOf("  function renderSecurityUpdates("), script.indexOf("  async function loadStatus("));
const panel = html.slice(html.indexOf('<section id="securityUpdates"'), html.indexOf("</section>", html.indexOf('<section id="securityUpdates"')));
assert.ok(panel.includes("Settings → Security &amp; Updates"));
assert.ok(!/<(?:button|a|input|form)\b/.test(panel));
assert.ok(!/innerHTML|jsonFetch|fetch\(/.test(fragment));
assert.ok(script.includes("renderSecurityUpdates(status.securityUpdates)"));
assert.ok(css.includes(".updatePanel.attention #updatesBadge"));
const nodes = new Map();
for (const [,id] of panel.matchAll(/id="(\w+)"/g)) {
  const classes = new Set();
  nodes.set(id, {
    textContent: "",
    classList: {
      toggle(name, active) { if (active) classes.add(name); else classes.delete(name); },
      contains(name) { return classes.has(name); }
    }
  });
}
const $ = id => nodes.get(id);
const context = {$};
vm.runInNewContext(fragment, context);
const render = context.renderSecurityUpdates;
const badge = $("updatesBadge");
const attention = () => $("securityUpdates").classList.contains("attention");
const detailsVisible = () => !$("updatesDetails").classList.contains("hidden");

const pending = {state: "pending", attention: true, available: 3, message: "Choose a time.",
                 lastCheck: "2026-12-18 20:15", nextRun: "", rebootRequired: false};
render(pending);
assert.equal(attention(), true);
assert.equal(badge.textContent, "Action needed");
assert.equal($("updatesCount").textContent, "3");
assert.equal($("updatesChecked").textContent, pending.lastCheck);
assert.equal($("updatesNext").textContent, "Not scheduled");
assert.equal(detailsVisible(), true);

render({...pending, attention: false, state: "scheduled", nextRun: "2026-12-19 03:00"});
assert.equal(attention(), false);
assert.equal(badge.textContent, "Scheduled");
assert.equal($("updatesNext").textContent, "2026-12-19 03:00");

render({...pending, attention: false, rebootRequired: true, available: 0});
assert.equal(attention(), true);
assert.equal(badge.textContent, "Restart needed");
assert.equal($("updatesCount").textContent, "0");

render({...pending, attention: false, state: "idle", lastCheck: "", available: 0});
assert.equal(attention(), false);
assert.equal($("updatesCount").textContent, "—");
assert.equal($("updatesChecked").textContent, "No successful check yet");
for (const invalid of [undefined, null, {state: "__proto__"}, {state: "unknown"}]) {
  render(invalid);
  assert.equal(attention(), false);
  assert.equal(badge.textContent, "Unavailable");
  assert.equal(detailsVisible(), false);
}
const controls = {
  restartFrameosButton: {}, restartUploaderButton: {}, rebootSteveButton: {}, shutdownSteveButton: {},
  systemControlStatus: {},
  async jsonFetch(path) {
    assert.equal(path, "/api/system-control");
    return controls.capability;
  }
};
const systemLoader = script.slice(script.indexOf("  async function loadSystemControl("), script.indexOf("  async function requestSystemControl("));
vm.runInNewContext(systemLoader, controls);
controls.capability = {ready: true, actions: ["restart-frameos", "restart-uploader"], powerPaused: true};
await controls.loadSystemControl();
assert.equal(controls.restartFrameosButton.disabled, false);
assert.equal(controls.restartUploaderButton.disabled, false);
assert.equal(controls.rebootSteveButton.disabled, true);
assert.equal(controls.shutdownSteveButton.disabled, true);
assert.ok(controls.systemControlStatus.textContent.includes("paused"));
controls.capability = {ready: true, actions: ["restart-frameos", "restart-uploader", "reboot", "shutdown"]};
await controls.loadSystemControl();
assert.equal(controls.rebootSteveButton.disabled, false);
assert.equal(controls.shutdownSteveButton.disabled, false);
console.log("PASS CSMP Security & Updates badge, scheduling, unavailable states and power controls");
