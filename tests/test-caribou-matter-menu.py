"""Exercise the physical Settings flow and FrameOS renderer without opening pairing."""
from pathlib import Path
import json, runpy, sys, subprocess, tempfile, unittest
from types import SimpleNamespace
from unittest.mock import patch

PROFILE = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"


DEVICES = {"Screen":"screen", "Weather":"weather", "Calendar":"calendar",
           "Cowbell":"cowbell", "Action Hub":"extras"}


def controller(folder):
    with patch.dict(sys.modules, {"pwd":SimpleNamespace()}):
        request = runpy.run_path(str(PROFILE / "steveos-first-run.py"))["settings_request"]
    module = request.__globals__
    state = {"state":"ready","controllers":[],
             "labels":{"screen":"Caribou Screen", "weather":"Lou Weather",
                       "calendar":"Lou Calendar", "cowbell":"More Cowbell", "extras":"Lou Extras"}}
    history = []
    def fake(action):
        history.append(action)
        if action.startswith("rename:"):
            data = json.loads(action.removeprefix("rename:"))
            assert set(data) == {"key", "name"} and data["key"] in state["labels"]
            name = data["name"].strip()
            assert 1 <= len(name.encode("utf-8")) <= 32
            changed = {**state["labels"], data["key"]:name}
            if len({"".join(value.upper().split()) for value in changed.values()}) < len(changed):
                return dict(state, nameError="That name is already in use.")
            state["labels"] = changed
        if action == "names" or action.startswith("rename:"):
            return dict(state)
        if action=="extras":
            return dict(state, state="pairing", extras=True,
                        invite={"matrix":[[1]*25 for _ in range(25)],"seconds":120,"code":"00000000000"})
        if action=="cancel" and state["state"]=="paired":
            return state
        if action.startswith(("allow:", "deny:")):
            command, name = action.split(":")
            flags = set(state.get("actions", []))
            (flags.add if command == "allow" else flags.remove)(name)
            state["actions"] = sorted(flags)
        state["state"] = {"pair":"pairing","cancel":"ready","pause":"paused","resume":"paired"}.get(action,state["state"])
        if state["state"]=="pairing":
            return dict(state,invite={"matrix":[[1]*25 for _ in range(25)],"seconds":120,"code":"00000000000"})
        return {k:v for k,v in state.items() if k != "labels"}
    present = Path(__file__)
    draft = folder / "settings.json"
    module.update(MATTER_UNIT=present, MATTER_SOCKET=str(present), matter_request=fake, SETTINGS_DRAFT=draft,
                  ACCESS_ENABLED=present, POINTER_SPEED=present, TERMINAL_UNIT=present, PENDING=folder/"pending",
                  current_settings=lambda:dict(module["initial"](),step="settings",keepPhotos=True))
    def tap(page,label):
        x,y,w,h = next(b[:4] for b in page["buttons"] if b[4]==label)
        return request("settings-tap",(x+w//2,y+h//2))
    return request, tap, state, history, draft


def fixture(folder):
    request, tap, state, history, draft = controller(folder)
    home=request("settings-open")
    ready=tap(home,"Smart Home")
    pairing=tap(ready,"Pair Smart Home")
    assert pairing["matterMatrix"] and "00000000000" not in draft.read_text() and "invite" not in draft.read_text()
    assert tap(pairing,"Cancel Pairing")["matterState"]=="ready"
    state.update(state="paired",controllers=["Google Home"])
    paired=request("settings-status")
    actions=tap(paired,"Pair Actions")
    assert actions["matterMatrix"] and "00000000000" not in draft.read_text()
    assert actions["matterHeading"]=="Add action hub"
    paired=tap(actions,"Cancel Pairing")
    state.update(extraPaired=True)
    connected=request("settings-status")
    assert all(btn[4]!="Pair Actions" for btn in connected["buttons"])
    changes=[]
    page=paired
    for label in ("Weather", "Calendar", "Cowbell"):
        page=tap(page,label+" · Off")
        assert any(btn[4]==label+" · On" and btn[5] for btn in page["buttons"])
        changes.append("allow:"+label.lower())
    page=tap(page,"Calendar · On")
    assert state["actions"]==["cowbell","weather"]
    assert any(btn[4]=="Calendar · Off" and not btn[5] for btn in page["buttons"])
    paused=tap(page,"Pause Matter")
    assert tap(paused,"Resume Matter")["matterState"]=="paired"
    assert tap(paired,"Back to Settings")["step"]=="settings"
    assert history==["status","pair","cancel","status","extras","cancel","status",*changes,"deny:calendar","pause","resume"]
    return [home,ready,pairing,paired,paused,actions,connected]


RENDER = r"""
const assert=require("node:assert/strict");
const {src,pages}=JSON.parse(require("fs").readFileSync(0,"utf8"));
const render=new Function(src.replace("export function get","function get")+"\nreturn get;")();
const results=pages.map((page,i)=>{
  let state={caribouActiveAt:Date.now(),steveLocalResponse:page};
  globalThis.frameos={svg:v=>v,setState:(k,v)=>state[k]=v,setNextSleep:()=>{}};
  const body=render({state,frame:{width:1280,height:800}});
  assert.ok(body.includes("Smart Home"));
  if(page.step!=="settings") assert.ok(body.includes("Stays open until closed"));
  assert.ok(!body.includes("…"),"clipped labels on "+i);
  return body;
});
process.stdout.write(JSON.stringify(results));
"""


def render(src,pages):
    return json.loads(subprocess.check_output(["node","-e",RENDER],
        input=json.dumps(dict(src=src,pages=pages)).encode(),timeout=15))


class SmartHome(unittest.TestCase):
    def check_render(self,pages):
        for page in pages:
            for i,(x,y,w,h,*_) in enumerate(page["buttons"]):
                self.assertTrue(0<=x<x+w<=1280 and 0<=y<y+h<=800)
                for a,b,c,d,*_ in page["buttons"][:i]:
                    self.assertTrue(x+w<=a or a+c<=x or y+h<=b or b+d<=y)
        return render(runpy.run_path(str(PROFILE/"build-touch-menu.py"))["SETTINGS_VIEW"],pages)

    def test_navigation(self):
        with tempfile.TemporaryDirectory() as temp:
            pages=fixture(Path(temp))
        rendered = self.check_render(pages)
        self.assertIn("Setup code", rendered[2])
        self.assertIn("Google Home", rendered[3])
        self.assertIn("Resume Matter", rendered[4])

    def test_settings_keyboard_routes_only_name_pages(self):
        menu = runpy.run_path(str(PROFILE / "build-touch-menu.py"))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "scenes.json"
            old = ("e-tap-weather-if", "e-weather-cond", "e-weather-then", "e-weather-else")
            path.write_text(json.dumps([dict(id=menu["SLIDESHOW"], edges=[dict(id=e) for e in old])]))
            menu["build"](Path(temp), PROFILE.parents[1] / "scenes/steve-5150-control-menu.json")
            scenes = json.loads(path.read_bytes())
        menu["add_settings"](scenes, startup_screen=True, native_controls=True, csmp_tile=True)
        scene = next(s for s in scenes if s["id"] == menu["SETTINGS_SCENE"])
        nodes = {n["id"]:n["data"] for n in scene["nodes"]}
        self.assertEqual(nodes["textInput"]["keyword"], "textInput")
        self.assertEqual(nodes["keyDown"]["keyword"], "keyDown")
        js = scene["apps"]["steveLocalKey"]["sources"]["app.js"]
        subprocess.run(["node", "-e", r"""
const assert = require("node:assert/strict");
const {gate,js} = JSON.parse(require("fs").readFileSync(0,"utf8"));
const accepts = new Function("state","context","return "+gate);
const run = new Function(js.replace("export function run","function run")+"\nreturn run;")();
const text = {event:"textInput", payload:{text:"Z"}};
const enter = {event:"keyDown", payload:{key:"Enter"}};
assert.equal(accepts({steveLocalView:{step:"settings"}}, text),false);
assert.equal(accepts({steveLocalResponse:{step:"smart-home"}}, enter),false);
assert.equal(accepts({steveLocalView:{step:"matter-edit"}}, text),true);
assert.equal(accepts({steveLocalResponse:{step:"matter-names"}}, enter),true);
const calls=[];
globalThis.frameos={setState(){},httpRequest(url,r){calls.push([url,JSON.parse(r.body)]);return {status:204}}};
run({},text);
run({},enter);
const url="http://127.0.0.1:8788/settings-matter-key";
assert.deepEqual(calls,[[url,{text:"Z"}],[url,{key:"Enter",shift:false}]]);
"""], input=json.dumps(dict(gate=nodes["accept-key"]["codeJS"],js=js)), text=True, check=True, timeout=15)

    def test_device_names_in_each_state(self):
        pages = []
        for mode, extras in (("ready",False), ("paired",False), ("paired",True), ("paused",False)):
            with self.subTest(mode=mode, extras=extras), tempfile.TemporaryDirectory() as temp:
                request, tap, state, history, _ = controller(Path(temp))
                state.update(state=mode, extraPaired=extras)
                home = tap(request("settings-open"), "Smart Home")
                if extras:
                    # This used to open pairing even when Pair Actions was hidden.
                    home = request("settings-tap", (640,721))
                    self.assertNotIn("extras", history)
                    self.assertNotIn("matterMatrix", home)
                    self.assertEqual(home["step"], "smart-home")
                names = tap(home, "Device Names")
                pages.append(names)
                self.assertEqual(names["step"], "matter-names")
                for title, key in DEVICES.items():
                    self.assertTrue(any(state["labels"][key] in line[2] for line in names["lines"]))
                    edit = tap(names, title)
                    self.assertEqual(edit["step"], "matter-edit")
                    self.assertEqual(edit["matterName"], state["labels"][key])
                    names = tap(tap(edit, "Clear"), "Cancel")
                    self.assertEqual(names["step"], "matter-names")
                self.assertEqual(tap(names, "Back to Smart Home")["matterState"], mode)
                self.assertLessEqual(set(history), {"status", "names"})
        self.check_render(pages)

    def test_name_touch_and_keyboard(self):
        with tempfile.TemporaryDirectory() as temp:
            request, tap, state, history, _ = controller(Path(temp))
            def press(key):
                return request("settings-matter-key", keyboard={"key":key, "shift":False})
            def type_text(text):
                return request("settings-matter-key", keyboard={"text":text})
            home = tap(request("settings-open"), "Smart Home")
            names = tap(home, "Device Names")
            edit = tap(names, "Weather")
            page = tap(edit, "Clear")
            self.assertEqual(page["matterName"], "")
            for item in ("ABC", "F", "Space", "Symbols", "!", "Backspace"):
                page = tap(page, item)
            self.assertEqual(page["matterName"], "F ")
            typed = type_text("Sky")
            self.assertEqual(typed["matterName"], "F Sky")
            self.assertEqual(request("settings-status")["matterName"], "F Sky")
            saved = tap(typed, "Save Name")
            self.assertEqual(saved["step"], "matter-names")
            self.assertEqual(state["labels"]["weather"], "F Sky")
            self.assertTrue(any("F Sky" in line[2] for line in saved["lines"]))
            self.assertEqual(tap(saved, "Weather")["matterName"], "F Sky")
            self.assertEqual(press("Backspace")["matterName"], "F Sk")
            names = press("Escape")
            self.assertEqual(names["step"], "matter-names")
            self.assertEqual(state["labels"]["weather"], "F Sky")
            tap(names, "Screen")
            press("Clear")
            blank = tap(type_text("   "), "Save Name")
            self.assertEqual(blank["step"], "matter-edit")
            self.assertTrue(blank["message"])
            press("Clear")
            duplicate = tap(type_text("f sky"), "Save Name")
            self.assertEqual(duplicate["step"], "matter-edit")
            self.assertTrue(duplicate["message"])
            self.assertEqual(state["labels"]["screen"], "Caribou Screen")
            self.assertTrue(any(a.startswith("rename:") and json.loads(a[7:])["name"]=="f sky" for a in history))
            press("Clear")
            boundary = "é"*16
            self.assertEqual(type_text(boundary)["matterName"], boundary)
            too_long = type_text("x")
            self.assertEqual(too_long["matterName"], boundary)
            self.assertTrue(too_long["message"])
            self.assertEqual(press("Enter")["step"], "matter-names")
            self.assertEqual(state["labels"]["screen"], boundary)
            self.assertEqual(state["state"], "ready")
        bodies = self.check_render([edit, page, typed, saved, blank, duplicate, too_long])
        self.assertIn("F Sky", bodies[2].replace("\u00a0", " "))
        self.assertIn("F Sky", bodies[3])
        self.assertIn("32 / 32 bytes", bodies[-1])

    def test_unconfirmed_save_keeps_draft(self):
        with tempfile.TemporaryDirectory() as temp:
            request, tap, state, _, _ = controller(Path(temp))
            names = tap(tap(request("settings-open"), "Smart Home"), "Device Names")
            cleared = tap(tap(names, "Cowbell"), "Clear")
            entered = tap(cleared, "z")
            with patch.dict(request.__globals__, matter_request=lambda action:{"state":"waiting"}):
                failed = tap(entered, "Save Name")
            self.assertEqual(failed["step"], "matter-edit")
            self.assertTrue(failed["message"])
            self.assertEqual(failed["matterName"], "z")
            self.assertEqual(state["labels"]["cowbell"], "More Cowbell")
            self.assertEqual(tap(failed, "Save Name")["step"], "matter-names")
            self.assertEqual(state["labels"]["cowbell"], "z")


if __name__=="__main__":
    unittest.main()
