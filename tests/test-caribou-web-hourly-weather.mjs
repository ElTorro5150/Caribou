// Exercise the CSMP weather form without a device, browser session or network.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const html = await readFile("steve5150/templates/index.html", "utf8");
const script = await readFile("steve5150/static/steve5150.js", "utf8");
assert.match(html, /for="hourlyForecastEnabled">\s*<span>Show Hourly Forecast<\/span>\s*<input id="hourlyForecastEnabled" type="checkbox">/);
function fragment(start, end) {
  const pos = script.indexOf(start), stop = script.indexOf(end, pos);
  assert.ok(pos >= 0 && stop > pos);
  return script.slice(pos, stop);
}
const fields = new Map(Array.from(html.matchAll(/id="(\w+)"/g), ([,id]) => [id, {
  value: "", addEventListener() {}, replaceChildren(option) { this.value = option.value; }
}]));
const $ = id => id === "frameTimeZone" || id === "saveFrameTimeZone" ? null : fields.get(id);
const noop = () => {};
let settings = {enabled: true, clock: {enabled: true, style: "analog"}};
const browser = {
  $, Option: class { constructor(label, value) { this.value = value; } },
  clearNotice: noop, refreshWeather: noop, loadDisplaySchedule: noop, loadDisplayControl: noop,
  showNotice(message, severity) { assert.equal(severity, "success", message); },
  async jsonFetch(path, options) {
    assert.equal(path, "/api/weather");
    if (options) {
      assert.equal(options.method, "POST");
      const payload = JSON.parse(options.body);
      assert.equal(payload.clockStyle, "analog");
      assert.equal(payload.clockEnabled, true);
      settings = {...settings, ...payload};
    }
    return settings;
  }
};
vm.runInNewContext(
  fragment("  const weatherEnabled =", "  const countryNames =") +
  fragment("  function renderWeather(payload)", "  async function refreshWeather()"),
  browser
);
await browser.loadWeather();
const hourly = $("hourlyForecastEnabled"), overlay = $("weatherEnabled");
assert.equal(hourly.checked, true); // Existing installations have no saved preference yet.
hourly.checked = false;
await browser.saveWeather();
assert.equal(settings.enabled, true);
assert.equal(settings.hourlyForecastEnabled, false);
hourly.checked = true;
await browser.loadWeather();
assert.equal(hourly.checked, false);
overlay.checked = false;
hourly.checked = true;
await browser.saveWeather();
assert.equal(settings.enabled, false);
assert.equal(settings.hourlyForecastEnabled, true);
console.log("PASS CSMP hourly forecast default, independent save and reload");
