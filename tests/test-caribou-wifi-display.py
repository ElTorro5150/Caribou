"""Exercise the native Wi-Fi menu, scene timers and badge without a real radio."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "image/orange-pi-4-pro"
MENU = runpy.run_path(str(PROFILE / "build-touch-menu.py"))


def fixture():
    with patch.dict(sys.modules, {"pwd": SimpleNamespace()}):
        bridge = runpy.run_path(str(PROFILE / "steveos-first-run.py"))["controls_response"]
    sample = dict(style="bars", mirror=False, percent=67, connected=True)

    def api(path, payload=None, **kwargs):
        assert path in bridge.__globals__["FRAME_SETTINGS_PATHS"]
        if path == "/api/status":
            return {"network": {"available": True, "addresses": [
                {"label": "Ethernet", "address": "192.0.2.30"},
                {"label": "Wi-Fi", "address": "192.0.2.31"}]}}
        assert path == "/internal/touch/wifi-strength"
        if payload:
            sample.update(payload)
        return dict(sample)

    write = Mock()
    bridge.__globals__.update(CONTROL_MENUS={"status": PROFILE / "caribou-support-menu.py"},
                              frame_settings_api=api, write=write)
    state = {"step": "status", "directStatus": True}
    overview = bridge(state, opening="status")

    def tap(page, name):
        x, y, w, h, *_ = next(b for b in page["buttons"] if b[4] == name)
        return bridge(state, (x+w//2, y+h//2))

    bars = tap(overview, "Network")
    write.reset_mock()
    assert bridge(state)["wifiStrength"] == sample
    write.assert_not_called()
    pct = tap(bars, "Percent")
    mirrored = tap(pct, "Show on slideshow · Off")
    bar = tap(mirrored, "Level bar")
    stacked = tap(bar, "Wi-Fi bars")
    assert stacked["wifiStrength"] == dict(style="bars", mirror=True, percent=67, connected=True)
    assert "wifiStrength" not in tap(stacked, "Overview")
    return dict(menu=MENU["SETTINGS_VIEW"], overlay=(ROOT / "scenes/steve-widgets-overlay.js").read_text("utf-8"),
                overview=overview, bars=bars, percent=mirrored, bar=bar, stacked=stacked)


@unittest.skipUnless(shutil.which("node"), "Node is required for the two FrameOS renderers")
class WifiDisplayTests(unittest.TestCase):
    def test_native_scene_and_mirror(self):
        subprocess.run(["node", "-e", RENDER], input=json.dumps(fixture()), text=True,
                       encoding="utf-8", timeout=12, check=True)


RENDER = r"""
const assert=require("node:assert/strict");
const input=JSON.parse(require("node:fs").readFileSync(0,"utf8"));
const render=src=>new Function(src.replace("export function get","function get")+"\nreturn get;")();
const menu=render(input.menu), overlay=render(input.overlay);
let now=100000, sleep=null, requests=0, reading={connected:true,percent:42}, payload={};
Date.now=()=>now;
let state={caribouActiveAt:now}, app={state,frame:{width:1280,height:800}};
globalThis.frameos={
  svg:value=>value, setState:(k,v)=>state[k]=v, setNextSleep:v=>sleep=v,
  httpRequest:(url,opts)=>{
    assert.equal(url,"http://127.0.0.1:5151/internal/wifi-strength");
    assert.equal(opts.method,"GET");
    requests++;
    if (!reading) throw new Error("temporary outage");
    return {status:200,body:JSON.stringify(reading)};
  },
  fetchJson:url=>{assert.equal(url,"http://127.0.0.1:5151/internal/weather");return payload}
};
function show(page) {
  sleep=null;
  if (page) state.steveLocalResponse=page;
  return menu(app);
}
const count=(s,str)=>s.split(str).length-1;
assert.match(show(input.bars),/Wi-Fi signal/);
assert.equal(sleep,5);
assert.equal(count(show(),'width="32" height='),5);
assert.equal(requests,0);
assert.match(show(input.bar),/width="171.52"/);
assert.match(show(input.percent),/>67%<\/text>/);
now+=4999;
show();
assert.equal(requests,0);
now++;
assert.match(show(),/>42%<\/text>/);
assert.equal(requests,1);
assert.equal(sleep,5);
now+=5000;
reading={connected:false,percent:42};
assert.match(show(),/Not connected/);
now+=5000;
reading=null;
assert.match(show(),/Signal unavailable/);
now+=5000;
reading={connected:true,percent:0};
assert.match(show(),/>0%<\/text>/);
now+=9000;
show();
assert.equal(sleep,1); // polling does not postpone idle return
assert.equal(state.caribouActiveAt,100000);
assert.doesNotMatch(show(input.overview),/Wi-Fi signal/);
now=200000;
state={photoDueAt:now+40000,weatherCornerSeed:1};
app.state=state;
const draw=signal=>{
  sleep=null;
  payload.wifiStrength=signal;
  return overlay(app,{});
};
const hidden=draw(input.bars.wifiStrength);
assert.doesNotMatch(hidden,/Wi-Fi/);
assert.equal(hidden,draw(undefined));
assert.match(draw(input.percent.wifiStrength),/>67%<\/text>/);
assert.equal(sleep,null); // no additional full-photo decode on a timer
assert.equal(count(draw(input.stacked.wifiStrength),'width="7" height='),5);
assert.match(draw(input.bar.wifiStrength),/width="58.96"/);
assert.match(draw({...input.percent.wifiStrength,connected:false}),/No Wi-Fi/);
assert.match(draw({...input.percent.wifiStrength,percent:null}),/Wi-Fi —/);
for(const size of [[1280,800],[1024,600],[1366,768]]) {
  [app.frame.width,app.frame.height]=size;
  for(const corner of ["upper-left","lower-left","upper-right","lower-right"]) {
    for(const combined of [true,false]) {
      payload={enabled:true,corner,weather:{temperatureF:70,condition:"clear"},
        clock:{enabled:true,style:"analog",combined,hour:11,minute:55,corner:"upper-right",nextTickSeconds:19}};
      draw(undefined);
      const hits=JSON.stringify([state.clockBounds,state.weatherHitBounds]);
      const svg=draw(input.percent.wifiStrength);
      assert.equal(JSON.stringify([state.clockBounds,state.weatherHitBounds]),hits);
      const [,x,y]=svg.match(/<rect x="(\d+)" y="(\d+)" width="143" height="46"/).map(Number);
      assert(x>=0 && y>=0 && x+143<=size[0] && y+46<=size[1]);
      for(const b of [state.weatherBounds,state.clockBounds])
        assert(x>=b.x+b.width || y>=b.y+b.height || x+143<=b.x || y+46<=b.y);
      assert.equal(sleep,19);
      assert.equal(state.photoDueAt,now+40000);
    }
  }
}
"""


if __name__ == "__main__":
    unittest.main()
