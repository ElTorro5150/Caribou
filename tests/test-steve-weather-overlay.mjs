import assert from "node:assert/strict";
import fs from "node:fs/promises";

const sceneDoc = JSON.parse(await fs.readFile("scenes/steve-local-swipe.json", "utf8"));
const scene = sceneDoc[0];

function moduleUrl(source) {
  return "data:text/javascript;base64," + Buffer.from(source).toString("base64");
}

const overlaySource = scene.apps.steveWeatherOverlay.sources["app.js"];
const refreshSource = scene.apps.steveWeatherRefresh.sources["app.js"];

let state = {
  weatherEnabled: false,
  weatherCorner: "lower-right",
  weatherRefreshNonce: "",
};

let fetched = 0;
let refreshCalls = 0;
let svgCalls = [];
globalThis.frameos = {
  fetchJson(url) {
    fetched += 1;
    assert.equal(url, "http://127.0.0.1:5151/internal/weather");
    return {
      enabled: true,
      corner: "upper-left",
      weather: {
        temperatureF: 71,
        description: "Clear",
        condition: "clear",
      },
    };
  },
  svg(svg, spec) {
    svgCalls.push({ svg, spec });
    return { svg, spec };
  },
  setState(key, value) {
    state[key] = value;
  },
  httpRequest(url, options) {
    refreshCalls += 1;
    assert.equal(url, "http://127.0.0.1:5151/internal/weather/refresh");
    assert.equal(options.method, "POST");
    return { status: 200, body: "{}" };
  },
  log() {},
};

try {
  const overlay = await import(moduleUrl(overlaySource));
  const app = {
    frame: { width: 1024, height: 600 },
    state,
  };
  const image = overlay.get(app, { event: "render" });
  assert.equal(fetched, 1);
  assert.equal(state.weatherEnabled, true);
  assert.equal(state.weatherCorner, "upper-left");
  assert.equal(image.spec.width, 1024);
  assert.equal(image.spec.height, 600);
  assert.match(image.svg, /71°/);
  assert.match(image.svg, /Clear/);
  assert.match(image.svg, /x="18" y="18"/);

  frameos.fetchJson = () => ({ enabled: false, corner: "lower-right", weather: null });
  const hidden = overlay.get(app, { event: "render" });
  assert.equal(state.weatherEnabled, false);
  assert.equal(state.weatherCorner, "lower-right");
  assert.doesNotMatch(hidden.svg, /71°/);

  frameos.fetchJson = () => ({enabled:true,corner:"random",units:"celsius",weather:{temperatureF:68,description:"Clear",condition:"clear"}});
  state.currentFilename="one.jpg";
  const randomFirst=overlay.get(app,{});
  assert.match(randomFirst.svg,/20°C/);
  const firstCorner=state.weatherCorner;
  assert.equal(overlay.get(app,{}).svg,randomFirst.svg);
  state.currentFilename="two.jpg"; overlay.get(app,{});
  state.currentFilename="one.jpg";
  assert.equal(overlay.get(app,{}).svg,randomFirst.svg);
  assert.equal(state.weatherCorner,firstCorner);
  const seed=state.weatherCornerSeed;
  frameos.fetchJson = () => ({enabled:false,corner:"random",weather:null});
  assert.doesNotMatch(overlay.get(app,{}).svg,/20°C/);
  assert.equal(state.weatherCornerSeed,seed);

  const local = { enabled: true, weather: { temperatureF: 68, condition: "rain" } };
  frameos.fetchJson = () => ({ ...local, isDay: false });
  assert.match(overlay.get(app, {}).svg, /fill="#60a5fa"/);
  assert.doesNotMatch(overlay.get(app, {}).svg, /fill="#fbbf24"/);
  local.weather.condition = "partly-cloudy";
  frameos.fetchJson = () => ({ ...local, isDay: true });
  assert.match(overlay.get(app, {}).svg, /fill="#fbbf24"/);
  assert.match(overlay.get(app, {}).svg, /fill="#dbeafe"/);
  frameos.fetchJson = () => ({ ...local, isDay: false, moonPhase: 0.25 });
  const waxing = overlay.get(app, {}).svg;
  assert.match(waxing, /<path d=/);
  frameos.fetchJson = () => ({ ...local, isDay: false, moonPhase: 0.75 });
  assert.notEqual(overlay.get(app, {}).svg, waxing);

  const refresh = await import(moduleUrl(refreshSource));
  refresh.run(app, { event: "tap" });
  assert.equal(refreshCalls, 1);
  assert.ok(String(state.weatherRefreshNonce).length > 0);

  console.log("PASS: weather overlay renders cached data, hides cleanly, and refreshes over loopback.");
} finally {
  delete globalThis.frameos;
}

