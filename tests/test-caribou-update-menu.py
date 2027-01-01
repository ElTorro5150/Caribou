"""Offline touch, keyboard, scene routing and power interlock tests for Security & Updates."""
from contextlib import contextmanager, nullcontext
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
from unittest.mock import patch
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "image/orange-pi-4-pro"
CURRENT_RELEASE = runpy.run_path(str(PROFILE / "release-version.py"))["current"]()
MENU = runpy.run_path(str(PROFILE / "build-touch-menu.py"))
OVERLAY = (ROOT / "scenes/steve-widgets-overlay.js").read_text(encoding="utf-8")
CLIENT = runpy.run_path(str(PROFILE / "updates/client.py"))


class Clock(dt.datetime):
    @classmethod
    def now(cls, zone):
        return cls(2026, 12, 31, 23, 30, tzinfo=zone)


class UpdateMenu(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        stub = SimpleNamespace(atomic_json=None, load_json=None, make_request=None)
        with patch.dict(sys.modules, dict(pwd=stub, fcntl=stub, display_control=stub)), patch.object(sys, "path", list(sys.path)):
            api = runpy.run_path(str(PROFILE / "steveos-first-run.py"))
            self.handler = runpy.run_path(str(PROFILE / "steveos-menu-power.py"))["Handler"]
        self.calls = []
        self.commands = []
        self.info = CLIENT["public"]("pending", "Debian fixes available. Update now or choose a time.", True, 4,
                                     "2026-12-31 21:30", "2027-01-01 21:30")
        self.zone = "America/Chicago"
        self.blocking = False
        self.locked = False
        self.scenes = []
        self.client = {"status": lambda: dict(self.info), "request": self.submit, "transaction": self.transaction}
        self.request = api["settings_request"]
        present = Path(__file__)
        self.m = self.request.__globals__
        self.m.update(SETTINGS_DRAFT=root / "settings.json", PENDING=root / "pending", BUILD_VERSION=root / "version",
                      current_settings=lambda: dict(api["initial"](), timezone=self.zone, step="settings", keepPhotos=True),
                      MATTER_UNIT=present, POINTER_SPEED=present, TERMINAL_UNIT=present, ACCESS_ENABLED=present,
                      UPDATES_CLIENT=present, UPDATE_INSTALLING=root / "installing",
                      runpy=SimpleNamespace(run_path=lambda _: self.client),
                      dt=SimpleNamespace(datetime=Clock, timedelta=dt.timedelta), available_timezones=lambda: {"UTC"})
        self.m["BUILD_VERSION"].write_text(CURRENT_RELEASE["display"])
        self.m.update(dispatch=self.scenes.append)
        self.handler.do_POST.__globals__.update(picker_lock=nullcontext, command=self.fake_command,
                                                 runpy=SimpleNamespace(run_path=lambda _: self.m))

    @contextmanager
    def transaction(self):
        if self.blocking:
            raise BlockingIOError()
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def fake_command(self, *command):
        self.assertTrue(self.locked)
        self.commands.append(command)

    def submit(self, action, when=None):
        zone = ZoneInfo(self.zone)
        data = {}
        CLIENT["enqueue"](data, action, when, int(Clock.now(zone).timestamp()), zone)
        self.calls.append((action, when))
        if action == "schedule":
            self.info.update(state="scheduled", message="Security update scheduled.", attention=False,
                             nextRun=CLIENT["stamp"](data["due"], zone))
        else:
            self.info.update(state="queued", message="Check queued." if action == "check" else "Update queued.")
        return dict(self.info)

    def local(self, route, payload=None, *, headers=None, expected=200):
        instance = object.__new__(self.handler)
        instance.path = "/" + route
        instance.headers = Message()
        for key, value in {"Host": "127.0.0.1:8788", "X-SteveOS-Action": route.split("?")[0], **(headers or {})}.items():
            instance.headers[key] = value
        if payload is not None:
            body = json.dumps(payload).encode()
            instance.headers["Content-Length"] = str(len(body))
            instance.headers["Content-Type"] = "application/json"
            instance.rfile = BytesIO(body)
        results = []
        instance.reply = lambda status, data=None: results.append((status, data))
        (instance.do_GET if route == "updates-status" else instance.do_POST)()
        (status, data), = results
        self.assertEqual(status, expected)
        return data

    def tap(self, page, label, occurrence=0):
        x, y, w, h = [button[:4] for button in page["buttons"] if button[4] == label][occurrence]
        prefix = "settings" if page["step"] == "settings" else "settings-updates"
        return self.local(f"{prefix}-tap?x={x+w//2}&y={y+h//2}")

    def test_touch_and_keyboard(self):
        home = self.local("settings-open")
        self.assertEqual(home["osVersion"], CURRENT_RELEASE["display"])
        self.tap(home, "Security & Updates")
        self.assertEqual(self.scenes, [MENU["UPDATES_SCENE"]])
        page = self.local("settings-open-updates")
        self.assertEqual(page["update"], self.info)
        self.assertTrue(page["stayOpen"])
        self.assertFalse(self.calls)
        self.assertEqual(self.local("settings-matter-key", {"key": "Enter", "shift": False}), {})
        self.assertFalse(self.calls)
        editing = self.tap(page, "Choose Date & Time")
        self.assertEqual((editing["date"], editing["hour"], editing["minute"]), ("Fri, Jan 01, 2027", "00", "00"))
        editing = self.tap(self.tap(self.tap(editing, "+"), "+", 1), "+", 2)
        scheduled = self.tap(editing, "Schedule Update")
        self.assertEqual(self.calls, [("schedule", "2027-01-02T01:01")])
        self.assertEqual(scheduled["update"]["nextRun"], "2027-01-02 01:01")
        self.assertEqual(self.local("updates-status"), {"attention": False, "rebootRequired": False})
        editing = self.tap(scheduled, "Choose Date & Time")
        self.tap(self.tap(editing, "Tomorrow"), "Schedule Update")
        self.assertEqual(self.calls[-1], ("schedule", "2027-01-01T23:30"))
        def key(name):
            return self.local("settings-updates-key", {"key": name, "shift": False})
        key("Tab")
        key("ArrowRight")
        self.assertEqual(key("Enter")["update"]["state"], "queued")
        self.assertEqual(self.calls[-1], ("check", None))
        self.info.update(state="pending")
        page = self.local("settings-updates-status")
        queued = self.tap(page, "Update Now")
        self.assertEqual(self.calls[-1], ("now", None))
        self.tap(queued, "Update Now")
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(queued["countdownRefresh"], 3)
        key("Escape")
        self.assertEqual(self.scenes[-1], MENU["SETTINGS_SCENE"])
        self.local("settings-open-updates")
        self.local("settings-updates-tap?x=1100&y=50")
        self.assertEqual(self.scenes[-1], MENU["SLIDESHOW"])
        self.assertFalse(self.m["SETTINGS_DRAFT"].exists())

    def test_bad_input_busy_and_stale_draft(self):
        for bad in ({"Host": "other"}, {"Origin": "https://other"}, {"X-Forwarded-For": "other"},
                    {"Sec-Fetch-Site": "same-origin"}, {"X-SteveOS-Action": ""}):
            self.local("updates-status", headers=bad, expected=403)
            self.local("settings-open-updates", headers=bad, expected=403)
        self.assertEqual(self.local("settings-updates-tap?x=1111&y=700"), {})
        self.m["PENDING"].touch()
        self.assertFalse(self.local("updates-status")["attention"])
        self.local("settings-open-updates")
        self.assertEqual(self.scenes.pop(), MENU["SETUP"])
        self.m["PENDING"].unlink()
        page = self.local("settings-open-updates")
        editing = self.tap(page, "Choose Date & Time")
        too_early = self.tap(self.tap(editing, "-"), "Schedule Update")
        self.assertIn("at least one minute", too_early["message"])
        self.zone = "UTC"
        retry = self.tap(self.tap(editing, "In 1 Hour"), "Schedule Update")
        self.assertIn("Time zone changed", retry["message"])
        self.info.update(state="installing")
        self.tap(retry, "Schedule Update")
        self.assertFalse(self.calls)
        self.client["status"] = lambda: (_ for _ in ()).throw(OSError("private details"))
        page = self.local("settings-open-updates")
        self.assertNotIn("private", json.dumps(page))
        self.assertEqual(page["update"]["state"], "unavailable")
        self.assertTrue(all(b[-1] for b in page["buttons"][1:]))
        self.tap(page, "Back to Settings")
        self.assertEqual(self.scenes[-1], MENU["SETTINGS_SCENE"])

    def test_power_reset_and_restore_interlock(self):
        marker = self.m["UPDATE_INSTALLING"]
        marker.touch()
        with patch.object(subprocess, "run") as run:
            for mode in ("installing", "lock"):
                if mode == "lock":
                    marker.unlink()
                    self.blocking = True
                for power in ("shutdown", "reboot"):
                    self.assertIn("update", self.local(power, expected=409)["error"])
                for keep in (True, False):
                    state = {"keepPhotos": keep}
                    self.m["start_factory_reset"](state)
                    self.assertIn("update", state["message"])
                self.client.update(view=lambda state: dict(buttons=[[32, 400, 300, 70, "Restore", "apply", False, False]]),
                                   tap=lambda *args: self.fail("Unexpected restore"))
                draft = {"step": "owner-restore", "control": {}}
                self.m["controls_response"](draft, (50, 440))
                self.assertIn("update", draft["control"]["message"])
            self.assertFalse(self.commands)
            run.assert_not_called()
        self.blocking = False
        self.local("reboot", expected=204)
        self.assertEqual(self.commands.pop()[-1], "reboot")

    def test_renderer_and_gestures(self):
        slides = json.loads((ROOT / "scenes/steve-local-swipe.json").read_bytes())
        slide = slides[0]
        slide["edges"] = [edge for edge in slide["edges"] if edge["source"] != "steve-control-tap"]
        slide["edges"].append(MENU["link"]("opi-tap-menu", "steve-control-tap", "steve-control-open-menu"))
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "scenes.json"
            out.write_text(json.dumps([slide | {"edges": [dict(id=e) for e in
                           ("e-tap-weather-if", "e-weather-cond", "e-weather-then", "e-weather-else")]}]))
            MENU["build"](out.parent, ROOT / "scenes/steve-5150-control-menu.json")
            scenes = [slide, *json.loads(out.read_bytes())[1:]]
        MENU["add_settings"](scenes, startup_screen=True, native_controls=True, csmp_tile=True)
        MENU["add_main_menu_feedback"](scenes)
        MENU["add_weather_detail"](scenes, OVERLAY)
        update = next(scene for scene in scenes if scene["id"] == MENU["UPDATES_SCENE"])
        self.assertIn("settings-open-updates", update["apps"]["steveLocalOpen"]["sources"]["app.js"])
        self.assertIn("settings-updates-tap", update["apps"]["steveLocalTap"]["sources"]["app.js"])
        self.assertIn("settings-updates-key", update["apps"]["steveLocalKey"]["sources"]["app.js"])
        home = self.local("settings-open")
        pages = [self.local("settings-open-updates")]
        pages.append(self.tap(pages[0], "Choose Date & Time"))
        self.info.update(state="reboot", rebootRequired=True, message="Restart the frame to finish applying updates.")
        pages.append(self.local("settings-open-updates"))
        for page in [home, *pages]:
            for i, (x,y,w,h,*_) in enumerate(page["buttons"]):
                self.assertTrue(0<=x<x+w<=1280 and 0<=y<y+h<=800)
                for a,b,c,d,*_ in page["buttons"][:i]:
                    self.assertTrue(x+w<=a or a+c<=x or y+h<=b or b+d<=y)
        power = next(scene for scene in scenes if scene["id"] == MENU["POWER_CONFIRM"]["reboot"][0])
        payload = dict(slide=slide, overlay=OVERLAY, update=update, pages=pages, home=home,
                       settings=MENU["SETTINGS_VIEW"], power=power)
        subprocess.run(["node", "-e", RENDER], input=json.dumps(payload), text=True, timeout=15, check=True)


RENDER = r"""
const assert=require("node:assert/strict");
const {slide,overlay,update,pages,home,settings,power}=JSON.parse(require("node:fs").readFileSync(0,"utf8"));
const load=(src)=>new Function(src.replace("export function get","function get")+"\nreturn get;")();
const render=load(update.apps.steveLocalView.sources["app.js"]);
let state={updateDecision:{}}, now=1000, calls=0, warning=true, reboot=false, payload={}, timer;
Date.now=()=>now;
const app={state,frame:{width:1280,height:800}};
globalThis.frameos={
  svg:v=>v,setState:(k,v)=>state[k]=v,setNextSleep:seconds=>timer=seconds,
  fetchJson:()=>payload,httpRequest:(url,opts)=>{
    assert.equal(url,"http://127.0.0.1:8788/updates-status");
    assert.equal(opts.method,"GET");assert.equal(opts.headers["X-SteveOS-Action"],"updates-status");
    calls++;
    if(warning===null) throw Error("offline");
    return {status:200,body:JSON.stringify({attention:warning,rebootRequired:reboot})};
  }
};
state.steveLocalResponse=home;
const settingsSvg=load(settings)(app);
assert.match(settingsSvg,/Security &amp; Updates/);assert.match(settingsSvg,/About/);
assert.doesNotMatch(settingsSvg,/\u2026/);
for(const [i,page] of pages.entries()){
  state.steveLocalResponse=page;
  const svg=render(app);
  assert.match(svg,/Stays open until closed/);assert.match(svg,/Close/);
  assert.doesNotMatch(svg,/\u2026/);assert.equal(timer,30);
  if(i===0){
    assert.match(svg,/Update Now/);assert.match(svg,/Choose Date &amp; Time/);
    assert(svg.includes(page.update.lastCheck) && svg.includes(page.update.nextRun));
  }
  if(i===1){assert.match(svg,/Hour \(24h\)/);assert.match(svg,/Schedule Update/)}
  if(i===2)assert.match(svg,/Choose Reboot/);
}
const widgets=load(overlay), graph=Object.fromEntries(slide.nodes.map(n=>[n.id,n]));
const branch=(id,out)=>slide.edges.find(e=>e.source===id && e.sourceHandle===out)?.target;
function follow(id,x,y){
  for(let i=0;i<8;i++){
    if(!id || graph[id].type==="dispatch" || id==="forecast-close") return id;
    const test=slide.edges.find(e=>e.target===id && e.targetHandle==="fieldInput/condition").source;
    const hit=new Function("state","context","return "+graph[test].data.codeJS)(state,{payload:{x,y}});
    id=branch(id,hit?"field/thenNode":"field/elseNode");
  }
  assert.fail("Unexpected routing cycle");
}
assert.equal(graph["updates-open"].data.config.sceneId,update.id);
assert(slide.fields.some(f=>f.name==="updateDecision" && f.persist==="memory" && f.value==="{}"));
assert.match(widgets(app),/Review updates/); // no clock or weather configured
widgets(app);assert.equal(calls,1);
const {x,y,width,height}=state.updateBounds;
for(const event of ["opi-tap-menu","weather-detail-double"]){
  const first=slide.edges.find(e=>e.id===event).target;
  assert.equal(follow(first,x,y),"updates-open");
  assert.equal(follow(first,x+width-1,y+height-1),"updates-open");
  assert.notEqual(follow(first,x+width,y),"updates-open");
  state.caribouForecast={until:now+5000};
  assert.equal(follow(first,x,y),"forecast-close"); // the automatic forecast covers the badge
  state.caribouForecast=null;
}
for(const size of [[1280,800],[1024,600],[1366,768]]){
  [app.frame.width,app.frame.height]=size;
  for(const corner of ["upper-left","lower-left","upper-right","lower-right"]){
    for(const combined of [true,false]){
      payload={enabled:true,corner,weather:{temperatureF:70,condition:"clear"},
        wifiStrength:{mirror:true,style:"bar",connected:true,percent:70},
        clock:{enabled:true,style:"analog",combined,hour:11,minute:55,corner:"lower-right",nextTickSeconds:20}};
      const svg=widgets(app);
      const b=state.updateBounds;
      const [,x,y]=svg.match(/<rect x="(\d+)" y="(\d+)" width="173" height="46"/).map(Number);
      assert(b.x>=0 && b.y>=0 && b.x+b.width<=size[0] && b.y+b.height<=size[1]);
      for(const o of [state.weatherBounds,state.clockBounds,{x,y,width:173,height:46}])
        assert(b.x>=o.x+o.width || b.y>=o.y+o.height || b.x+b.width<=o.x || b.y+b.height<=o.y);
      assert.equal(timer,20);
    }
  }
}
now+=61000;reboot=true;assert.match(widgets(app),/Restart required/);
now+=61000;warning=false;assert.doesNotMatch(widgets(app),/Security/);assert.equal(state.updateBounds,null);
now+=61000;warning=null;assert.doesNotMatch(widgets(app),/Security/);assert.equal(state.updateBounds,null);
assert.equal(calls,4);
const confirm=load(power.apps.steveLocalView.sources["app.js"]);
const request=new Function(power.apps.steveLocalTap.sources["app.js"].replace(
  "export function run","function run")+"\nreturn run;")();
frameos.httpRequest=(url,opts)=>{assert.ok(url.endsWith("/reboot"));return {status:409}};
request(app,{payload:{x:80,y:390}});
assert.match(confirm(app),/update is in progress/);
now+=20000;
assert.doesNotMatch(confirm(app),/update is in progress/);
"""


if __name__ == "__main__":
    unittest.main()
