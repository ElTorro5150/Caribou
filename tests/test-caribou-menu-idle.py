"""Exercise native scene dispatch timing and stay-open labels without frame access."""
from pathlib import Path
import json
import runpy
import subprocess
import unittest


PROFILE = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"
M = runpy.run_path(str(PROFILE / "build-touch-menu.py"))


class MenuTimer(unittest.TestCase):
    def test_routing_idle_deadlines_and_hints(self):
        settings = M["local_scene"](M["SETTINGS_SCENE"], "Settings", M["SETTINGS_VIEW"],
                                    tap=M["SETTINGS_TAP"], open_action=M["SETTINGS_OPEN"])
        M["add_startup_preview"](settings)
        M["add_panel_image"](settings, "photos", "photo-panel-preview", (656, 279), "startup-preview-skip")
        M["add_panel_image"](settings, "remote", "remote-panel-preview", (850, 254), "photo-panel-preview-skip")
        power = M["local_scene"](M["SHUTDOWN"], "Power", M["POWER_VIEW"], tap="export function run() {}")
        for scene in (settings, power):
            M["add_idle_return"](scene)
            M["add_idle_return"](scene)
            home, = [node for node in scene["nodes"] if node["id"] == "idle-home"]
            self.assertEqual(home["data"]["config"]["sceneId"], M["SLIDESHOW"])
            self.assertEqual(len({e["id"] for e in scene["edges"]}), len(scene["edges"]))
            edges = {(e["source"], e["sourceHandle"]): e["target"] for e in scene["edges"]}
            self.assertEqual(edges["render", "next"], "idle-if")
            self.assertEqual(edges["idle-if", "field/thenNode"], "idle-home")
            self.assertEqual(edges["idle-if", "field/elseNode"],
                             "startup-preview-if" if scene is settings else "image")
            for action in ("tap", "open", "pointerDown"):
                self.assertEqual(edges[action, "next"], "idle-" + action)
                self.assertIn(("idle-" + action, "next"), edges)
        views = {name: M[name + "_VIEW"] for name in ("WIFI", "PAIRING", "SETUP", "WEATHER_DETAIL")}
        subprocess.run(["node", "--input-type=module", "-e", r"""
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const {settings, power, views}=JSON.parse(readFileSync(0,'utf8'));
let clock=100000;
Date.now=()=>clock;
let state={}, sleep=[];
globalThis.frameos={
  setState:(key,value)=>{state[key]=value;},
  setNextSleep:s=>sleep.push(s),
  fetchJson:()=>null, httpRequest:()=>({status:503}), svg:s=>s,
};
const load=code=>import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
const script=(scene, id)=>new Function('state','return '+scene.nodes.find(n=>n.id===id).data.codeJS);
for (const scene of [settings,power]){
  const stamp=script(scene, 'idle-open-now');
  const expire=script(scene, 'idle-elapsed');
  const view=await load(scene.apps.steveLocalView.sources['app.js']);
  state={caribouActiveAt:stamp()};
  let app={state};
  const show=(stayOpen=false)=>{
    state.steveLocalResponse={step:'settings',title:'Device',description:'',buttons:[],stayOpen};
    sleep=[];
    return view.get(app);
  };
  assert.doesNotMatch(show(),/Stays open until closed/);
  assert.deepEqual(sleep,[30]);
  clock+=12000;
  show();
  assert.deepEqual(sleep,[18]); // A redraw is not an interaction.
  assert.equal(expire(state),false);
  state.caribouActiveAt=script(scene,'idle-tap-now')();
  clock+=29999;
  assert.equal(expire(state),false);
  clock+=1;
  assert.equal(expire(state),true);
  if(scene===settings){
    assert.match(show(true),/Stays open until closed/);
    assert.deepEqual(sleep,[]);
    clock+=600000;
    assert.equal(expire(state),false);
    state.caribouActiveAt=script(scene,'idle-pointerDown-now')();
    state.stevePress=[100,400,clock+320];
    show(false);
    assert.deepEqual(sleep,[0.32]);
    clock+=320;
    show(false);
    assert.deepEqual(sleep,[29.68]);
    clock+=29680;
    assert.equal(expire(state),true);
  }
}
for (const [name,src] of Object.entries(views)){
  const view=await load(src);
  state={};
  assert.match(view.get({state}),/Stays open until closed/,name);
}
"""], input=json.dumps(dict(settings=settings, power=power, views=views)), text=True, check=True)


if __name__ == "__main__":
    unittest.main()
