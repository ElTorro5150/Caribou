"""Exercise the physical Settings flow and FrameOS renderer without opening pairing."""
from pathlib import Path
import json, runpy, sys, subprocess, tempfile, unittest
from types import SimpleNamespace
from unittest.mock import patch

PROFILE = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"


def fixture(folder):
    with patch.dict(sys.modules, {"pwd":SimpleNamespace()}):
        request = runpy.run_path(str(PROFILE / "steveos-first-run.py"))["settings_request"]
    module = request.__globals__
    state = {"state":"ready","controllers":[]}
    history = []
    def fake(action):
        history.append(action)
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
        return state
    present = Path(__file__)
    draft = folder / "settings.json"
    module.update(MATTER_UNIT=present, MATTER_SOCKET=str(present), matter_request=fake, SETTINGS_DRAFT=draft,
                  ACCESS_ENABLED=present, POINTER_SPEED=present, TERMINAL_UNIT=present, PENDING=folder/"pending",
                  current_settings=lambda:dict(module["initial"](),step="settings",keepPhotos=True))
    def tap(page,label):
        x,y,w,h = next(b[:4] for b in page["buttons"] if b[4]==label)
        return request("settings-tap",(x+w//2,y+h//2))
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
  if(i) assert.ok(body.includes("Stays open until closed"));
  assert.ok(!body.includes("…"),"clipped labels on "+i);
  return body;
});
assert.match(results[2],/Setup code/);
assert.match(results[3],/Google Home/);
assert.match(results[4],/Resume Matter/);
process.stdout.write(JSON.stringify(results));
"""


def render(src,pages):
    return json.loads(subprocess.check_output(["node","-e",RENDER],
        input=json.dumps(dict(src=src,pages=pages)).encode(),timeout=15))


class SmartHome(unittest.TestCase):
    def test_navigation(self):
        with tempfile.TemporaryDirectory() as temp:
            pages=fixture(Path(temp))
        for page in pages:
            for i,(x,y,w,h,*_) in enumerate(page["buttons"]):
                self.assertTrue(0<=x<x+w<=1280 and 0<=y<y+h<=800)
                for a,b,c,d,*_ in page["buttons"][:i]:
                    self.assertTrue(x+w<=a or a+c<=x or y+h<=b or b+d<=y)
        render(runpy.run_path(str(PROFILE/"build-touch-menu.py"))["SETTINGS_VIEW"],pages)


if __name__=="__main__":
    unittest.main()
