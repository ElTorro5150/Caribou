"""Exercise the actual FrameOS forecast graph with a synthetic clock, no display or system changes."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "image/orange-pi-4-pro"
MENU = runpy.run_path(str(PROFILE / "build-touch-menu.py"))


def build_scenes():
    scenes = json.loads((ROOT / "scenes/steve-local-swipe.json").read_bytes())
    # Prepare the same entry point as the OPi board profile, before the weather/clock upgrade.
    slide = scenes[0]
    slide["edges"] = [e for e in slide["edges"] if e["source"] != "steve-control-tap"]
    slide["edges"].append(MENU["link"]("opi-tap-menu", "steve-control-tap", "steve-control-open-menu"))
    scenes.append({"id": MENU["CALENDAR_SCENE"]})
    overlay = (ROOT / "scenes/steve-widgets-overlay.js").read_text(encoding="utf-8")
    MENU["add_weather_detail"](scenes, overlay)
    slide["apps"]["steveWeatherOverlay"]["sources"]["app.js"] = overlay
    return scenes


class HourlyWeatherTest(unittest.TestCase):
    def test_no_duplicate_nodes_after_live_install(self):
        scenes = build_scenes()
        expected = json.dumps(scenes)
        MENU["add_hourly_weather"](scenes)
        self.assertEqual(json.dumps(scenes), expected)
        slide = scenes[0]
        nodes = {node["id"] for node in slide["nodes"]}
        self.assertEqual(len(nodes), len(slide["nodes"]))
        edges = slide["edges"]
        self.assertEqual(len(edges), len({edge["id"] for edge in edges}))
        self.assertTrue(all(edge["source"] in nodes and edge["target"] in nodes for edge in edges))
        for field in slide["fields"]:
            if field["name"] in {"caribouHour", "caribouForecast"}:
                self.assertEqual((field["access"], field["persist"]), ("private", "memory"))
        self.assertFalse(any(node["id"].startswith("forecast-") and
                             node["data"]["keyword"] == "setCurrentScene" for node in slide["nodes"]
                             if node["type"] == "dispatch"))

    def test_display_access_is_read_only_and_fails_closed(self):
        helper = SimpleNamespace(atomic_json=None, make_request=None, load_json=None)
        with patch.dict(sys.modules, {"display_control": helper, "fcntl": SimpleNamespace()}), \
                patch.object(sys, "path", list(sys.path)):
            probe = runpy.run_path(str(PROFILE / "steveos-menu-power.py"))["display_allows_forecast"]
        auto = {"screenAwake": None, "mode": "auto", "applied": True, "error": None}
        for status, enabled, expected in (
                (None, False, False), ({}, False, False), (auto, False, True), (auto, True, False),
                (dict(auto, mode="asleep"), False, False), (dict(auto, applied=False), False, False),
                (dict(auto, error="failed"), False, False), (dict(auto, screenAwake=True), True, True),
                (dict(auto, screenAwake=False), False, False)):
            probe.__globals__["load_json"] = lambda p: status if p.name == "status.json" else {"enabled": enabled}
            self.assertEqual(probe(), expected)

    @unittest.skipUnless(shutil.which("node"), "Node required to exercise the embedded JavaScript")
    def test_render_and_navigation(self):
        scenes = build_scenes()
        run_render_test(scenes)


def run_render_test(scenes):
    payload = {name: next(scene for scene in scenes if scene["id"] == MENU[key])
               for name, key in (("slide", "SLIDESHOW"), ("detail", "WEATHER_DETAIL"))}
    subprocess.run(["node", "-e", RENDER_TEST], input=json.dumps(payload), text=True, check=True, timeout=12)


RENDER_TEST = r"""
const assert = require("node:assert/strict");
const {slide,detail}=JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const boundary=new Date(2026,11,12,13,0,0).getTime();
let now=boundary-1000, timer, visible=true, fetchCount=0;
Date.now=()=>now;
const state={weatherEnabled:true,photoDueAt:now+600000,clockBounds:null,navCommand:"hold",
  weatherHitBounds:{x:100,y:60,width:120,height:60}};
const app={state};
const cached={enabled:true, location:"Test City", weather:{temperatureF:49,description:"Cloudy"},
  forecastDays:[{day:"Today",condition:"cloudy",highF:54,lowF:36,description:"Cloudy"}]};
global.frameos={
  setState:(key,value)=>{ state[key]=value; },
  setNextSleep:seconds=>{ timer=seconds; },
  svg:image=>image,
  httpRequest:(url,options)=>{
    assert(url.endsWith("/display-status"));assert.equal(options.method,"GET");
    return {status:200,body:JSON.stringify({allowForecast:visible})};
  },
  fetchJson:url=>{assert(url.endsWith("/internal/weather")); fetchCount++; return cached; }
};
const load=(scene,key,method="run")=>new Function(
  scene.apps[key].sources["app.js"].replace("export function","function")+"\nreturn "+method)();
const nodes=Object.fromEntries(slide.nodes.map(n=>[n.id,n]));
const edge=(id,out="next")=>slide.edges.find(e=>e.source===id&&e.sourceHandle===out)?.target;
const context={payload:{}};
function follow(id) {
  for(let steps=0;steps<16;steps++) {
    if(!id || id==="render-image" || id==="forecast-image")return id;
    const node=nodes[id];
    if(node.type==="dispatch")return node.data.config.sceneId || node.data.keyword;
    if(node.data.keyword==="logic/ifElse") {
      const source=slide.edges.find(e=>e.target===id&&e.targetHandle==="fieldInput/condition").source;
      const yes=new Function("state","context","return "+nodes[source].data.codeJS)(state,context);
      id=edge(id,yes?"field/thenNode":"field/elseNode");
    } else {
      if(node.type==="app")load(slide,node.data.keyword)(app,context);
      id=edge(id);
    }
  }
  throw Error("unexpected routing loop");
}
const render=()=>follow("render-event");
const forecast=load(slide,"caribouForecastView","get");
const manual=load(detail,"steveLocalView","get");
assert.equal(render(),"render-image");
state.navCommand="";
load(slide,"caribouForecastBoundary")(app);
assert.equal(timer,1);
now=boundary;
assert.equal(render(),"forecast-image");
const svg=forecast(app);
assert(svg.includes("Hourly forecast") && svg.includes("60 seconds") && svg.includes("Today"));
assert(!svg.includes("Stays open")); assert.equal(timer,60);
cached.forecastDays[0].description="Partly Sunny then Slight Chance Rain Showers";
const wrapped=forecast(app);
assert(wrapped.includes("Partly") && wrapped.includes("Showers") && !wrapped.includes("\u2026"));
cached.forecastDays[0].description="Cloudy";
now+=20000;
assert.equal(render(),"forecast-image"); forecast(app);
assert.equal(timer,40); assert.equal(fetchCount,1);
now+=36000;
assert.equal(render(),"forecast-image"); forecast(app);
assert.equal(timer,4); assert.equal(fetchCount,1);
now+=4000;
assert.equal(render(),"render-image"); assert.equal(render(),"render-image");
assert.equal(fetchCount,1);
now=boundary+3600000;
assert.equal(render(),"forecast-image");
assert.equal(follow("steve-control-tap"),"render");
assert.equal(render(),"render-image");
now+=3600000; visible=false;
assert.equal(render(),"render-image");visible=true;
assert.equal(render(),"render-image");
now+=3600000; cached.enabled=false;
assert.equal(render(),"render-image");cached.enabled=true;
now+=3600000; state.navCommand="hold"; // return from menu
assert.equal(render(),"render-image");state.navCommand="";
assert.equal(render(),"render-image");
now+=3600000;state.navCommand="next";
assert.equal(render(),"render-image");state.navCommand="";
now+=7200000;assert.equal(render(),"render-image"); // skipped when unavailable
now+=3690000;assert.equal(render(),"render-image"); // late render
now=boundary+9*3600000;assert.equal(render(),"forecast-image");
state.navCommand="prev";assert.equal(render(),"render-image");state.navCommand="";
now+=3600000; cached.hourlyForecastEnabled=false;
assert.equal(render(),"render-image");
assert.equal(state.weatherEnabled,true);
state.clockBounds={x:230,y:60,width:110,height:60};
context.payload={x:240,y:80};
assert.equal(follow("steve-control-tap"),undefined);
assert.equal(follow("weather-detail-double-tap"),"51505150-5150-4515-8515-43414c454e44");
context.payload.x=120;
assert.equal(follow("steve-control-tap"),undefined);
assert.equal(follow("weather-detail-double-tap"),detail.id);
const opened=manual(app);
assert(opened.includes("Stays open until closed") && opened.includes("Today"));assert.equal(timer,60);
cached.hourlyForecastEnabled=true;
assert.equal(render(),"render-image"); // Re-enabling never replays the skipped hour.
now+=3600000;
assert.equal(render(),"forecast-image");
assert.equal(follow("steve-control-tap"),"render");
context.payload.x=500;
assert.equal(follow("steve-control-tap"),nodes["steve-control-open-menu"].data.config.sceneId);

// Let the real widget and photo renderers schedule every redraw for a day.
const photo=load(slide,"steveSwipeSlideshow","get");
const widgets=load(slide,"steveWeatherOverlay","get");
const boundarySleep=load(slide,"caribouForecastBoundary");
frameos.listAssets=()=>["one.png","two.png","three.png"];
frameos.loadAssetImage=name=>name;
app.frame={width:1280,height:800};
for (const enabled of [true,false]) for (const cycleSeconds of [15,60,300,3600])
for (const hourlyForecastEnabled of [true,false]) {
  now=boundary-1350000;
  const end=now+86400000;
  let cards=0;
  cached.hourlyForecastEnabled=hourlyForecastEnabled;
  for (const key of Object.keys(state)) delete state[key];
  Object.assign(state,{navCommand:"hold",cycleSeconds});
  for (let n=0; now<end; n++) {
    assert(n<15000,"unexpected render loop");
    cached.clock={enabled,text:"3:15 PM",date:"Friday",nextTickSeconds:60-now%60000/1000};
    timer=0;
    if (render()==="forecast-image") {
      forecast(app);
      assert.equal(timer,60);
      assert.equal(new Date(now).getMinutes(),0);
      cards++;
    } else {
      photo(app);widgets(app);boundarySleep(app);
    }
    assert(timer>0 && timer<=3600);
    now+=Math.ceil(timer*1000)+65;
  }
  assert.equal(cards,hourlyForecastEnabled ? 24 : 0);
  assert(state.weatherEnabled && state.weatherHitBounds);
}
"""


if __name__ == "__main__":
    unittest.main()
