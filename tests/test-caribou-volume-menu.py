"""Exercise Settings, its loopback keyboard adapter and generated SVG without playing sound."""
from contextlib import nullcontext
import datetime as dt
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "image/orange-pi-4-pro"
CURRENT_RELEASE = runpy.run_path(str(PROFILE / "release-version.py"))["current"]()


def settings_scene():
    build = runpy.run_path(str(PROFILE / "build-touch-menu.py"))
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "scenes.json"
        edges = ("e-tap-weather-if", "e-weather-cond", "e-weather-then", "e-weather-else")
        path.write_text(json.dumps([dict(id=build["SLIDESHOW"], edges=[dict(id=e) for e in edges])]))
        build["build"](Path(temp), ROOT / "scenes/steve-5150-control-menu.json")
        scenes = json.loads(path.read_bytes())
    build["add_settings"](scenes, startup_screen=True, native_controls=True, csmp_tile=True)
    build["add_main_menu_feedback"](scenes)
    return next(scene for scene in scenes if scene["id"] == build["SETTINGS_SCENE"])


class VolumeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        audio = runpy.run_path(str(PROFILE/"caribou-cowbell.py"))
        self.prefs = folder/"volume.json"
        self.device = ("mock", "3.5 mm jack")
        audio["audio_status"].__globals__.update(PREFERENCES=self.prefs, _output=lambda: self.device)
        self.audio = audio
        stub = SimpleNamespace(atomic_json=None, load_json=None, make_request=None)
        with patch.dict(sys.modules, dict(pwd=stub, display_control=stub, fcntl=stub)), patch.object(sys, "path", list(sys.path)):
            self.handler = runpy.run_path(str(PROFILE/"steveos-menu-power.py"))["Handler"]
            self.api = runpy.run_path(str(PROFILE/"steveos-first-run.py"))["settings_request"].__globals__
        (folder/"version").write_text(CURRENT_RELEASE["display"] if "UPDATES_CLIENT" in self.api else "Caribou 2.0.0 Beta 3")
        self.play = Mock()
        self.dispatch = Mock()
        present = Path(__file__)
        self.api.update(
            ACCESS_ENABLED=present, POINTER_SPEED=present, BELL_PLAYER=present, AUDIO_CONTROL=present,
            MATTER_UNIT=present, TERMINAL_UNIT=present, UPDATES_CLIENT=present, PENDING=folder/"pending",
            BUILD_VERSION=folder/"version", SETTINGS_DRAFT=folder/"settings.json", dispatch=self.dispatch,
            runpy=SimpleNamespace(run_path=lambda _: self.audio), ZoneInfo=lambda _: dt.timezone.utc,
            current_settings=lambda: dict(self.api["initial"](), step="settings", keepPhotos=True),
            available_timezones=lambda: {"UTC"},
            subprocess=SimpleNamespace(run=self.play, SubprocessError=subprocess.SubprocessError))
        self.handler.do_POST.__globals__.update(picker_lock=nullcontext, runpy=SimpleNamespace(run_path=lambda _: self.api))

    def local(self, route, body=None, status=200, **headers):
        instance = object.__new__(self.handler)
        instance.path = "/"+route
        instance.headers = Message()
        for name, value in {"Host":"127.0.0.1:8788", "X-SteveOS-Action": route.split("?")[0], **headers}.items():
            instance.headers[name] = value
        if body is not None:
            data = json.dumps(body).encode()
            instance.headers["Content-Length"] = str(len(data))
            instance.headers["Content-Type"] = "application/json"
            instance.rfile = BytesIO(data)
        received = []
        instance.reply = lambda code, value=None: received.append((code, value))
        instance.do_POST()
        (code, response), = received
        self.assertEqual(code, status)
        return response

    def key(self, name, shift=False):
        payload = dict(text=name) if len(name)==1 else dict(key=name, shift=shift)
        return self.local("settings-volume-key", payload)

    def tap(self, page, label):
        x, y, w, h = next(row[:4] for row in page["buttons"] if row[4] == label)
        return self.coords(x+w//2, y+h//2)

    def coords(self, x, y):
        return self.local(f"settings-tap?x={x}&y={y}")

    def test_level_bounds_mute_and_playback(self):
        home = self.local("settings-open")
        page = self.tap(home, "Volume")
        self.assertEqual(page["audio"], dict(volume=35, muted=False, available=True, output="3.5 mm jack"))
        self.assertFalse(self.prefs.exists())
        self.assertEqual(self.tap(page, "+")["audio"]["volume"], 40)
        self.assertEqual(self.tap(page, "-")["audio"]["volume"], 35)
        x,y,w,h = page["track"]
        for px, py, level in ((x-1,y,35),(x,y,0),(x+w//2,y+h//2,50),(x+w-1,y+h-1,100),(x,y+h,100)):
            self.assertEqual(self.coords(px,py)["audio"]["volume"],level)
        self.assertEqual(self.tap(page, "+")["audio"]["volume"],100)
        muted = self.tap(page,"Mute")
        self.assertTrue(muted["audio"]["muted"])
        self.assertTrue(self.tap(muted,"-")["audio"]["muted"])
        self.tap(muted,"Test Sound")
        self.play.assert_not_called()
        home = self.tap(muted,"Back to Settings")
        reopened = self.tap(home, "Volume")
        self.assertEqual((reopened["audio"]["volume"],reopened["audio"]["muted"]),(95,True))
        self.tap(reopened,"Unmute")
        self.tap(page,"Test Sound")
        self.play.assert_called_once_with(["/usr/bin/systemctl","start","caribou-cowbell@ring.service"],
                                          timeout=2, check=True, capture_output=True)
        self.coords(x,y)
        self.tap(page, "Test Sound")
        self.assertEqual(self.play.call_count, 1)
        self.coords(1100,50)
        self.dispatch.assert_called_once_with(self.api["MENU_SCENE"])

    def test_shortcuts_focus_and_stale_events(self):
        self.local("settings-open")
        self.assertEqual(self.key("m"), {})
        page = self.key("v")
        self.assertEqual(page["step"], "volume")
        self.assertEqual(self.key("ArrowRight")["audio"]["volume"],40)
        self.assertEqual(self.key("ArrowDown")["audio"]["volume"],35)
        self.assertTrue(self.key("m")["audio"]["muted"])
        self.assertFalse(self.key("m")["audio"]["muted"])
        self.assertEqual(tuple(self.key("Tab")["keyboardFocus"]), tuple(page["buttons"][0][:2]))
        self.assertEqual(self.key("Enter")["audio"]["volume"],30)
        self.assertEqual(tuple(self.key("Tab",True)["keyboardFocus"]), tuple(page["buttons"][-1][:2]))
        self.assertEqual(self.key("Enter")["step"],"settings")
        self.key("v")
        self.assertEqual(self.key("Escape")["step"],"settings")
        self.assertEqual(self.key("ArrowUp"),{})
        self.assertEqual(self.local("settings-matter-key",{"text":"m"}),{})
        self.local("settings-volume-key", {"text":"v"}, status=403, Origin="https://other")
        self.local("settings-volume-key", {"text":"v"}, status=403, Host="other")
        self.play.assert_not_called()

    def test_unavailable_status_errors_and_retry(self):
        self.local("settings-open")
        self.device = (None,"Unavailable")
        page = self.key("v")
        self.assertTrue(next(b[-1] for b in page["buttons"] if b[4]=="Test Sound"))
        self.tap(page,"Test Sound")
        self.play.assert_not_called()
        self.device = ("mock", "USB audio")
        self.assertEqual(self.local("settings-status")["audio"]["output"],"USB audio")
        self.play.side_effect = OSError("private error")
        failed = self.tap(page,"Test Sound")
        self.assertIn("Could not start", failed["message"])
        self.assertNotIn("private", json.dumps(failed))
        self.assertEqual(self.local("settings-status")["message"],failed["message"])
        self.audio["set_audio"] = Mock(side_effect=OSError("private error"))
        self.assertIn("Could not confirm",self.tap(page,"+")["message"])
        self.audio["audio_status"] = lambda: {"volume":999}
        unavailable = self.local("settings-status")
        self.assertIsNone(unavailable["audio"])
        self.assertTrue(all(b[-1] for b in unavailable["buttons"][:-1]))
        self.assertEqual(self.tap(unavailable,"Back to Settings")["step"],"settings")

    def test_scene_render_and_local_keyboard(self):
        scene = settings_scene()
        home = self.local("settings-open")
        page = self.tap(home,"Volume")
        muted = self.key("m")
        self.device = (None,"Unavailable")
        missing = self.local("settings-status")
        for screen in (home, page):
            rects = [row[:4] for row in screen["buttons"]]
            if screen.get("track"):
                rects.append(screen["track"])
            for i,(x,y,w,h) in enumerate(rects):
                self.assertTrue(32<=x<x+w<=1248 and 245<=y<y+h<=768)
                for a,b,c,d in rects[:i]:
                    self.assertTrue(x>=a+c or a>=x+w or y>=b+d or b>=y+h)
        result = subprocess.run(["node","-e",JS],input=json.dumps(dict(scene=scene,pages=[home,page,muted,missing])),
                                text=True,encoding="utf-8",check=True,stdout=subprocess.PIPE,timeout=15)
        for svg in json.loads(result.stdout):
            ET.fromstring(svg)
            self.assertNotIn("NaN",svg)


JS = r"""
const assert=require("node:assert/strict");
const {scene,pages}=JSON.parse(require("fs").readFileSync(0,"utf8"));
const src=name=>scene.apps[name].sources["app.js"].replace("export function ","function ");
const get=new Function(src("steveLocalView")+"\nreturn get")();
const run=new Function(src("steveLocalKey")+"\nreturn run")();
const gate=new Function("state","context","return "+scene.nodes.find(n=>n.id==="accept-key").data.codeJS);
const calls=[];
let state={};
globalThis.frameos={svg:v=>v, setNextSleep(){}, setState:(k,v)=>state[k]=v,
  httpRequest(url,r){calls.push([url,JSON.parse(r.body)]);return {status:204}}};
const images=pages.map(p=>{state={steveLocalResponse:p,caribouActiveAt:Date.now()};return get({state})});
assert.ok(images[1].includes("Esc returns"));
for(const [i,word] of ["Press V for volume","3.5 mm jack","Unmute","No output detected"].entries())
  assert.ok(images[i].includes(word));
for(const [page,key,accepted] of [[0,"v",true],[0,"m",false],[1,"ArrowLeft",true],[1,"m",true],[1,"v",false]]) {
  state={steveLocalView:pages[page]};
  const e={event:"keyDown",payload:{key}};
  assert.equal(gate(state,e),accepted);
  assert.equal(gate(state,{event:"textInput",payload:{text:key}}),false);
  assert.equal(gate(state,{event:"keyDown",payload:{key,repeat:true}}),false);
  if(accepted)run({state},e);
}
assert.deepEqual(calls.map(([url])=>url),Array(3).fill("http://127.0.0.1:8788/settings-volume-key"));
assert.deepEqual(calls.map(([,body])=>body),[{text:"v"},{key:"ArrowLeft",shift:false},{text:"m"}]);
process.stdout.write(JSON.stringify(images));
"""


if __name__ == "__main__":
    unittest.main()
