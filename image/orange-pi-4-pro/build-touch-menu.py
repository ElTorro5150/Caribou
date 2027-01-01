"""Adapt the shared touch menu to the Orange Pi display and local controls."""
import copy
import json
from pathlib import Path
import sys

SLIDESHOW = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
MENU = "4607bd7e-9825-5284-be7d-5e51f4815345"
STATUS = "51505150-5150-4515-8515-535441545553"
MENU_IDLE_SECONDS = 30
HOURLY_FORECAST_SECONDS = 60


def link(name, source, target, handle="next"):
    return dict(id=name, source=source, sourceHandle=handle, target=target, targetHandle="prev", type="appNodeEdge")


WIFI = "51505150-5150-4515-8515-535445564546"
SHUTDOWN = "51505150-5150-4515-8515-504f57455230"

PRESS_DOWN = """
export function run(app, context) {
  const p=context.payload;
  const x=Number(p.x), y=Number(p.y);
  if ((p.button??0)===0 && x>=0 && x<1280 && y>=0 && y<800) {
    frameos.setState("stevePress",[x,y,Date.now()+320]);
  }
}
"""
PRESS_CANCEL = 'export function run() { frameos.setState("stevePress",null); }'

def local_scene(scene_id, name, source, *, tap=None, open_action=None, press_feedback=True, keyboard=None):
    keyword = "steveLocalView"
    settings = {"execution": "interpreted", "backgroundColor": "#0b1020", "refreshInterval": 3600}
    nodes = [
        {"id": "render", "type": "event", "data": {"keyword": "render"}},
        {"id": "view", "type": "app", "data": {"keyword": keyword, "config": {}}},
        {"id": "image", "type": "app", "data": {"keyword": "render/image", "config": {"placement": "stretch"}}},
        {"id": "tap", "type": "event", "data": {"keyword": "tap"}},
        {"id": "back", "type": "dispatch", "data": {"keyword": "setCurrentScene", "config": {"sceneId": MENU}}},
    ]
    edges = [
        link("render-view", "render", "image"),
        dict(id="view-image", source="view", sourceHandle="fieldOutput", target="image",
             targetHandle="fieldInput/image", type="codeNodeEdge"),
    ]
    apps = {}
    for key, javascript, output in ((keyword, source, [{"name": "image", "type": "image"}]),
                                   ("steveLocalTap", tap, []), ("steveLocalOpen", open_action, []),
                                   ("steveLocalPress", PRESS_DOWN if press_feedback else None, []),
                                   ("steveLocalCancel", PRESS_CANCEL if press_feedback else None, []),
                                   ("steveLocalKey", keyboard, [])):
        if javascript:
            config = {"name": key, "category": "data" if output else "logic",
                      "version": "1.0.0", "fields": [], "output": output}
            apps[key] = {**config, "sources": {"config.json": json.dumps(config), "app.js": javascript}}
    if tap:
        nodes.extend([
            {"id": "tap-action", "type": "app", "data": {"keyword": "steveLocalTap", "config": {}}},
            {"id": "refresh", "type": "dispatch", "data": {"keyword": "render", "config": {}}},
            {"id": "back-hit", "type": "code", "data": {"code": "", "codeJS":
                "Number(context.payload.x)>=1000 && Number(context.payload.x)<1248 && Number(context.payload.y)>=25 && Number(context.payload.y)<89",
                "codeArgs": [], "codeOutputs": [{"name": "condition", "type": "boolean"}]}},
            {"id": "back-if", "type": "app", "data": {"keyword": "logic/ifElse", "config": {}}},
        ])
        edges.extend([
            link("tap-action", "tap", "tap-action"),
            link("tap-back-check", "tap-action", "back-if"),
            dict(id="back-condition", source="back-hit", sourceHandle="fieldOutput", target="back-if",
                 targetHandle="fieldInput/condition", type="codeNodeEdge"),
            link("go-back", "back-if", "back", "field/thenNode"),
            link("refresh-view", "back-if", "refresh", "field/elseNode"),
        ])
    else:
        edges.append(link("go-back", "tap", "back"))
    if open_action:
        nodes.extend([
            {"id": "open", "type": "event", "data": {"keyword": "open"}},
            {"id": "open-action", "type": "app", "data": {"keyword": "steveLocalOpen", "config": {}}},
        ])
        edges.extend([link("open-action", "open", "open-action"), link("open-refresh", "open-action", "refresh")])
    if keyboard:
        nodes.extend([
            {"id": "accept-key", "type": "code", "data": {"code": "", "codeJS": "Boolean(" + KEYBOARD_INPUT + ")",
                "codeArgs": [], "codeOutputs": [{"name": "condition", "type": "boolean"}]}},
            {"id": "key-if", "type": "app", "data": {"keyword": "logic/ifElse", "config": {}}},
            {"id": "key-action", "type": "app", "data": {"keyword": "steveLocalKey", "config": {}}},
        ])
        edges.extend([
            dict(id="key-condition", source="accept-key", sourceHandle="fieldOutput", target="key-if",
                 targetHandle="fieldInput/condition", type="codeNodeEdge"),
            link("key-accepted", "key-if", "key-action", "field/thenNode"),
            link("key-refresh", "key-action", "refresh"),
        ])
        for event in ("keyDown", "textInput"):
            nodes.append({"id": event, "type": "event", "data": {"keyword": event}})
            edges.append(link(event + "-action", event, "key-if"))
    if press_feedback:
        nodes.append({"id": "press-refresh", "type": "dispatch", "data": {"keyword": "render", "config": {}}})
        if press_feedback == "wifi":
            nodes.extend([
                {"id": "press-while-editing", "type": "app", "data": {"keyword": "logic/ifElse", "config": {}}},
                {"id": "press-editing", "type": "code", "data": {"code": "",
                    "codeJS": "Boolean(state.steveWifiEditing && !state.steveWifiJoining)",
                    "codeArgs": [], "codeOutputs": [{"name": "condition", "type": "boolean"}]}},
            ])
            edges.extend([
                dict(id="press-editing-condition", source="press-editing", sourceHandle="fieldOutput",
                     target="press-while-editing", targetHandle="fieldInput/condition", type="codeNodeEdge"),
                link("press-editing-render", "press-while-editing", "press-refresh", "field/thenNode"),
            ])
        for event, handler in (("pointerDown", "steveLocalPress"), ("pointerCancel", "steveLocalCancel")):
            action = event + "-action"
            nodes.extend([
                {"id": event, "type": "event", "data": {"keyword": event}},
                {"id": action, "type": "app", "data": {"keyword": handler, "config": {}}},
            ])
            target = "press-while-editing" if press_feedback == "wifi" else "press-refresh"
            edges.extend([link(action, event, action), link(action + "-render", action, target)])
    return {"id": scene_id, "name": name, "settings": settings, "fields": [], "nodes": nodes,
            "edges": edges, "apps": apps}


# Escape typographic glyphs in Python so legacy Windows editors cannot corrupt the SVG labels.
DRAW = """
const base = "http://127.0.0.1:8788";
const escape = value => String(value).replace(/[&<>"']/g, char =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&apos;"})[char]);
const text = (x,y,size,label,color="#f8fafc",anchor="start") =>
  `<text x="${x}" y="${y}" font-family="sans-serif" font-size="${size}" fill="${color}" text-anchor="${anchor}">${escape(label)}</text>`;
const glyphAdvance = glyph => {
  if (" ilI!|.,:;'".includes(glyph)) return 0.38;
  if ("WMwm@%&".includes(glyph)) return 0.99;
  return glyph.codePointAt(0)>127?1:0.72;
};
const fitText = (x,y,width,maxSize,label,color,minSize=19,anchor="start") => {
  const glyphs=Array.from(String(label??""));
  const advance=glyphs.reduce((total,glyph)=>total+glyphAdvance(glyph),0);
  const size=Math.max(minSize,Math.min(maxSize,Math.floor(width/Math.max(1,advance))));
  let shown=glyphs.join("");
  if (advance*size>width) {
    let remaining=width/size-glyphAdvance("\u2026");
    shown="";
    for (const glyph of glyphs) {
      remaining-=glyphAdvance(glyph);
      if (remaining<0) break;
      shown+=glyph;
    }
    shown=shown.trimEnd()+"\u2026";
  }
  return text(x,y,size,shown,color,anchor);
};
let visualPress, nextWake;
const beginView = app => {
  const press=app.state.stevePress;
  visualPress=press && press[2]>Date.now()?press:null;
  const last=Number(app.state.caribouActiveAt);
  nextWake=last>0 ? Math.max(0.05,Math.min(MENU_IDLE_MS,MENU_IDLE_MS+last-Date.now())/1000) : null;
};
const keyFlash = (app,data) =>
  Date.now()>=(app.state.stevePress?.[2]??0)+1000?data.keyFlash:null;
const button = (x,y,w,h,label,fill="#213955",color="#f8fafc",enabled=true,focused=false) => {
  const pressed=enabled && visualPress && visualPress[0]>=x && visualPress[0]<x+w &&
    visualPress[1]>=y && visualPress[1]<y+h;
  const edge=focused?' stroke="#f4cf8d" stroke-width="4"':pressed?' stroke="#a9d1ff" stroke-width="3"':"";
  return `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="14" fill="${pressed?"#506f99":fill}"${edge}/>` +
    fitText(x+(w<120?w/2:20),y+Math.round(h/2)+9,w-(w<120?20:40),
            w<120?31:26,label,color,18,w<120?"middle":"start");
};
const postJson = action => {
  try {
    const result=frameos.httpRequest(base+"/"+action, {
      method:"POST", headers:{"X-SteveOS-Action":action}, timeoutMs:3000
    });
    return result.status===200 ? JSON.parse(result.body) : null;
  } catch (_) { return null; }
};
const drawQR = (rows,left,top,scale) => {
  scale=Math.max(1,Math.min(scale,Math.floor(520/(rows.length+8))));
  const size=(rows.length+8)*scale;
  let path="";
  rows.forEach((row,y)=>row.forEach((dark,x)=>{
    if (dark) path+=`M${left+(x+4)*scale} ${top+(y+4)*scale}h${scale}v${scale}h-${scale}z`;
  }));
  return `<rect x="${left}" y="${top}" width="${size}" height="${size}" fill="white"/><path d="${path}" fill="black"/>`;
};
const page = (title,body,background='<rect width="1280" height="800" fill="#080f20"/>',hold=false,wake=null) => {
  // The keyboard flash, pending operation and inactivity timer share one render
  // deadline. Redrawing for UI feedback must never extend the inactivity window.
  const sleep=Math.min(hold?Infinity:nextWake??Infinity, wake??Infinity,
    visualPress?(visualPress[2]-Date.now())/1000:Infinity);
  if (Number.isFinite(sleep)) frameos.setNextSleep(Math.max(0.02,sleep));
  const heading=hold
    ? fitText(32,49,350,37,title,undefined,24)+text(32,80,20,"Stays open until closed","#92dfc9")
    : fitText(32,76,350,43,title,undefined,24);
  return frameos.svg(
  '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="800">' +
  background +
  '<rect width="1280" height="112" fill="#111d33"/>' +
  '<path d="M32 111H1248" stroke="#344b67"/>' + heading +
  button(1000,25,248,64,"Back to Menu") + body + '</svg>', {width:1280,height:800});
};
""".replace("MENU_IDLE_MS", str(MENU_IDLE_SECONDS * 1000))

REQUEST = """
function request(action, query="", timeoutMs=12000) {
  try {
    const result=frameos.httpRequest("http://127.0.0.1:8788/"+action+query, {
      method:"POST", headers:{"X-SteveOS-Action":action}, timeoutMs
    });
    return result.status===200?JSON.parse(result.body):null;
  } catch (_) { frameos.log("SteveOS local action failed", action); }
  return null;
}
"""

KEYBOARD_INPUT = """(() => {
  const p=context.payload;
  if (!p) return null;
  if (context.event === "textInput")
    return typeof p.text === "string" && p.text.length > 0 ? {text:p.text} : null;
  if (context.event !== "keyDown" || p.alt || p.meta) return null;
  if (p.ctrl) return p.code === "KeyA" && !p.repeat ? {key:"Clear",shift:false} : null;
  const keys=["Tab","Enter","Escape","Backspace","ArrowUp","ArrowDown","ArrowLeft","ArrowRight"];
  return keys.includes(p.key) && (!p.repeat || p.key === "Backspace")
    ? {key:p.key,shift:Boolean(p.shift)} : null;
})()"""

KEYBOARD_REQUEST = """
function keyboardRequest(action, input) {
  try {
    const result=frameos.httpRequest("http://127.0.0.1:8788/"+action, {
      method:"POST", headers:{"X-SteveOS-Action":action,"Content-Type":"application/json"},
      body:JSON.stringify(input), timeoutMs:18000
    });
    return result.status===200?JSON.parse(result.body):null;
  } catch (_) { return null; }
}
"""

KEYBOARD_HINT = 'text(32,104,17,"Tab or arrows to move \u00b7 Enter to choose \u00b7 Esc to go back","#b8d1e9")'

STATUS_VIEW = DRAW + """
export function get(app) {
  beginView(app);
  let data;
  try { data=frameos.fetchJson(base+"/status"); } catch (_) {}
  let body=text(32,159,25,"Orange Pi 4 Pro","#b8d1e9");
  for (const [key,label,x] of [["wifi","Wi-Fi",32],["ethernet","Ethernet",652]]) {
    const ips = data && data[key];
    let y=264;
    body+=`<rect x="${x}" y="194" width="596" height="316" rx="22" fill="#111d33"/>`;
    body+=text(x+24,y,32,label);
    y+=44;
    for (const address of (ips && ips.length ? ips : [data?"No address":"Unavailable"]).slice(0,5)) {
      body+=text(x+24,y,22,address,"#b8d1e9");
      y+=38;
    }
  }
  frameos.setNextSleep(10);
  return page(data?.deviceName ? data.deviceName+" \u00b7 Status" : "Status",body);
}
"""

WIFI_VIEW = DRAW.replace("hold=false", "hold=true") + """
// Keep the current keyboard in the renderer only. Scene state never holds a revealed password.
let keyboardView;
function wifiStatus(app) {
  const response=app.state.steveWifiResponse;
  const revision=app.state.steveWifiRevision;
  if (!response && keyboardView && keyboardView.revision===revision &&
      (visualPress || keyboardView.until>Date.now())) {
    return keyboardView.data;
  }
  keyboardView=null;
  if (response) frameos.setState("steveWifiResponse",null);
  if (response && !response.passwordVisible) return response;
  try {
    const result=frameos.httpRequest(base+"/wifi",{
      method:"GET",headers:{"X-SteveOS-Action":"wifi-view"},timeoutMs:1000
    });
    if (result.status===200) return JSON.parse(result.body);
  } catch (_) {}
  return response;
}

export function get(app) {
  beginView(app);
  const data=wifiStatus(app);
  frameos.setState("steveWifiEditing",Boolean(data?.network));
  if (data?.network && !data.joining && !keyboardView) {
    keyboardView={data,revision:app.state.steveWifiRevision,until:Date.now()+15000};
  }
  frameos.setState("steveWifiJoining",Boolean(data?.joining));
  frameos.setState("steveWifiRecoveryBusy",Boolean(data?.recoveryBusy));
  if (data?.recoveryBusy) {
    frameos.setNextSleep(1);
    return page("Wi-Fi recovery",text(32,155,30,data.message));
  }
  if (data?.joining) {
    frameos.setNextSleep(0.5);
    return page("Wi-Fi",
      '<rect width="1280" height="800" fill="#000" opacity=".65"/>' +
      '<rect x="202" y="294" width="876" height="212" rx="24" fill="#17263c" stroke="#506f99" stroke-width="2"/>' +
      text(258,410,38,"Joining Wi-Fi Network, Please Wait."));
  }
  // Upload mode is separate from editing a network password.
  const upload=data?.network?null:postJson("upload-status");
  const busy=upload && ["starting","active","stopping"].includes(upload.state);
  frameos.setState("directUploadBusy",Boolean(busy));
  if (busy) {
    frameos.setNextSleep(2);
    let body=button(410,25,280,64,"End Upload Wi-Fi");
    if (upload.matrix) {
      body+=text(32,145,29,"Scan to join the private upload network.") +
        text(32,193,23,"Then open https://steveos.local:5150/") + drawQR(upload.matrix,96,228,10);
    } else {
      body+=text(32,145,29,upload.state==="starting"?"Starting upload Wi-Fi\u2026":"Reconnecting to saved Wi-Fi\u2026");
    }
    return page("Upload Wi-Fi",body);
  }
  if (!data) {
    frameos.setNextSleep(2);
    return page("Wi-Fi",text(32,155,30,"Wi-Fi controls unavailable."));
  }
  let body="";
  if (upload && upload.state !== "needs-review") body+=button(410,25,280,64,"Start Upload Wi-Fi");
  if (data.network) {
    body+=fitText(32,149,data.secured?746:1216,34,data.network);
    const value=data.secured
      ? (data.passwordLength ? (data.password??"*".repeat(data.passwordLength)) : "Enter Wi-Fi password")
      : "This network is open.";
    body+=fitText(32,195,data.secured?746:1216,26,value);
  }
  if (data.message) body+=fitText(32,690,1216,23,data.message,"#fbbf80");
  const flash=app.state.steveWifiFlash;
  const flashTime=flash ? flash[2]-Date.now() : 0;
  for (const [x,y,w,h,label] of data.buttons) {
    const pressed=!visualPress && flashTime>0 && flash[0]===x && flash[1]===y;
    const focused=data.keyboardFocus?.[0]===x && data.keyboardFocus?.[1]===y;
    body+=button(x,y,w,h,label,pressed?"#506f99":undefined,undefined,true,focused);
  }
  frameos.setNextSleep(flashTime>0?Math.max(.02,flashTime/1000):15);
  return page("Wi-Fi",body);
}
"""

WIFI_TAP = REQUEST + """
export function run(app, context) {
  if (app.state.steveWifiJoining || app.state.steveWifiRecoveryBusy) return;
  const x=Math.floor(Number(context.payload.x)), y=Math.floor(Number(context.payload.y));
  const resumeAfterJoin = true;
  frameos.setState("steveWifiRevision",(app.state.steveWifiRevision??0)+1);
  frameos.setState("stevePress",null);
  frameos.setState("steveWifiResponse",null);
  if (x>=1000 && x<1248 && y>=25 && y<89) {
    if (app.state.directUploadBusy) request("upload-stop");
    request("wifi-exit");
  }
  else if (x>=410 && x<690 && y>=25 && y<89) request(app.state.directUploadBusy?"upload-stop":"upload-start");
  else if (app.state.directUploadBusy) return;
  else {
    const result=request("wifi-tap","?x="+x+"&y="+y+(resumeAfterJoin?"&resume=1":""),15000);
    if (result?.buttons && result.password===undefined) {
      frameos.setState("steveWifiResponse",result);
      frameos.setState("steveWifiJoining",result.joining);
      frameos.setState("steveWifiFlash",result.keyFlash?[...result.keyFlash,Date.now()+320]:null);
    }
  }
}
"""

WIFI_OPEN = REQUEST + """
export function run(app, context) {
  frameos.setState("steveWifiRevision",(app.state.steveWifiRevision??0)+1);
  frameos.setState("steveWifiEditing",false);
  frameos.setState("stevePress",null);
  frameos.setState("steveWifiResponse",null);
  frameos.setState("steveWifiJoining",false);
  frameos.setState("steveWifiFlash",null);
  frameos.setState("directUploadBusy",false);
  request("wifi-scan","",15000);
}
"""

WIFI_SETUP_KEY = KEYBOARD_REQUEST + """
export function run(app, context) {
  if (app.state.steveWifiJoining) return;
  const input=INPUT;
  if (!input) return;
  frameos.setState("steveWifiRevision",(app.state.steveWifiRevision??0)+1);
  frameos.setState("stevePress",null);
  frameos.setState("steveWifiResponse",null);
  frameos.setState("steveWifiFlash",null);
  const result=keyboardRequest("wifi-setup-key",input);
  if (result?.buttons && result.password===undefined) {
    frameos.setState("steveWifiResponse",result);
    frameos.setState("steveWifiJoining",result.joining);
  }
}
""".replace("INPUT", KEYBOARD_INPUT)

def wifi_scene(scene_id, name, back_scene=MENU, *, setup=False):
    view = WIFI_VIEW
    if setup:
        view = view.replace('const upload=data?.network?null:postJson("upload-status");', 'const upload=null;')
        view = view.replace('if (data.network) {', 'body+=' + KEYBOARD_HINT + ';\n  if (data.network) {')
    if back_scene != MENU:
        view = view.replace('"Back to Menu"', '"Back to Setup"' if setup else '"Back to Settings"')
    tap = WIFI_TAP.replace("const resumeAfterJoin = true;", "const resumeAfterJoin = false;") if setup else WIFI_TAP
    scene = local_scene(scene_id, name, view, tap=tap, open_action=WIFI_OPEN, press_feedback="wifi",
                        keyboard=WIFI_SETUP_KEY if setup else None)
    for node in scene["nodes"]:
        if node["id"] == "back":
            node["data"]["config"]["sceneId"] = back_scene
        elif node["id"] == "back-hit":
            node["data"]["codeJS"] += " && !state.steveWifiJoining"
    return scene


POWER_VIEW = DRAW + """
export function get(app) {
  beginView(app);
  return page("Power", text(32,165,29,"Choose what you want Steve to do.") +
    button(32,225,370,90,"Shut Down","#8b3038") +
    button(450,225,320,90,"Reboot"));
}
"""

POWER_CONFIRM = {
    "shutdown": ("51505150-5150-4515-8515-504f57455231", "Shut Down", "Use the power supply to turn Steve back on."),
    "reboot": ("51505150-5150-4515-8515-504f57455232", "Reboot", "The slideshow will return after Steve restarts."),
}


def add_power_options(scenes):
    menu = next(scene for scene in scenes if scene["id"] == MENU)
    label = next(node for node in menu["nodes"] if node["id"] == "menu-shutdown-text")
    label["data"]["config"]["text"] = "^(42)Power\n^(23)Shut down or reboot"
    index = next(index for index, scene in enumerate(scenes) if scene["id"] == SHUTDOWN)
    power = local_scene(SHUTDOWN, "SteveOS Power", POWER_VIEW, tap="export function run() {}")
    scenes[index] = power
    scenes[:] = [scene for scene in scenes if scene["id"] not in {item[0] for item in POWER_CONFIRM.values()}]
    previous = "back-if"
    for action, (scene_id, title, detail) in POWER_CONFIRM.items():
        left, right = (32, 402) if action == "shutdown" else (450, 770)
        power["nodes"].extend([
            {"id": action + "-hit", "type": "code", "data": {"code": "",
                "codeJS": f"Number(context.payload.x)>={left} && Number(context.payload.x)<{right} && Number(context.payload.y)>=225 && Number(context.payload.y)<315",
                "codeArgs": [], "codeOutputs": [{"name": "condition", "type": "boolean"}]}},
            {"id": action + "-if", "type": "app", "data": {"keyword": "logic/ifElse", "config": {}}},
            {"id": action + "-go", "type": "dispatch", "data": {"keyword": "setCurrentScene", "config": {"sceneId": scene_id}}},
        ])
        power["edges"].extend([
            link(action + "-branch", previous, action + "-if", "field/elseNode"),
            dict(id=action + "-condition", source=action + "-hit", sourceHandle="fieldOutput",
                 target=action + "-if", targetHandle="fieldInput/condition", type="codeNodeEdge"),
            link(action + "-dispatch", action + "-if", action + "-go", "field/thenNode"),
        ])
        previous = action + "-if"
        view = DRAW + f"""
export function get(app) {{
  beginView(app);
  return page({json.dumps(title)}, text(32,190,34,{json.dumps(title + " Steve?")}) +
    text(32,246,27,{json.dumps(detail)}) + button(32,335,370,90,"Confirm {title}","#8b3038") +
    (app.state.powerErrorUntil>Date.now()?text(32,488,25,"An update is in progress. Please try again when it finishes.","#ffc271"):""));
}}
"""
        tap = f"""
export function run(app, context) {{
  const x=Number(context.payload.x), y=Number(context.payload.y);
  if (x>=32 && x<402 && y>=335 && y<425) {{
    const action={json.dumps(action)};
    try {{
      const result=frameos.httpRequest("http://127.0.0.1:8788/"+action,{{
        method:"POST",headers:{{"X-SteveOS-Action":action}},timeoutMs:12000
      }});
      frameos.setState("powerErrorUntil",result.status===409?Date.now()+10000:0);
    }} catch (_) {{ frameos.log("Local power request failed",action); }}
  }}
}}
"""
        confirmation = local_scene(scene_id, "SteveOS Confirm " + title, view, tap=tap)
        next(node for node in confirmation["nodes"] if node["id"] == "back")["data"]["config"]["sceneId"] = SHUTDOWN
        confirmation["apps"]["steveLocalView"]["sources"]["app.js"] = view.replace(
            '"Back to Menu"', '"Cancel"')
        scenes.append(confirmation)
    power["edges"] = [edge for edge in power["edges"] if edge["id"] != "refresh-view"]


PAIRING = "51505150-5150-4515-8515-504149523031"
PAIRING_VIEW = DRAW.replace("hold=false", "hold=true") + """
export function get(app) {
  beginView(app);
  const invitation=postJson("pair-status");
  frameos.setNextSleep(2);
  if (!invitation || !invitation.matrix) {
    return page("Pair Device", text(32,160,30,"Create a one-time QR code for your phone or tablet.") +
      button(32,225,360,80,"Show Pairing QR"));
  }
  return page("Pair Device",text(32,145,29,"Scan with your phone or tablet to set up a passkey.") +
    text(32,193,23,"This invitation expires after two minutes.", "#b8d1e9") + drawQR(invitation.matrix,32,228,10));
}
"""
PAIRING_TAP = REQUEST + """
export function run(app, context) {
  const x=Number(context.payload.x), y=Number(context.payload.y);
  if (x>=1000 && x<1248 && y>=25 && y<89) request("pair-cancel");
  else if (x>=32 && x<392 && y>=225 && y<305) request("pair-open");
}
"""


def add_pairing(scenes):
    if any(scene["id"] == PAIRING for scene in scenes):
        return
    menu = next(scene for scene in scenes if scene["id"] == MENU)
    source = {node["id"]: node for node in menu["nodes"]}
    for kind in ("bg", "text", "hit", "if", "go"):
        node = copy.deepcopy(source[f"menu-shutdown-{kind}"])
        node["id"] = f"menu-pair-{kind}"
        if kind == "bg":
            node["data"]["config"].update(startColor="#456aa3", endColor="#273c63")
        elif kind == "text":
            node["data"]["config"]["text"] = "^(42)PAIR DEVICE\n^(23)Enroll a passkey"
        elif kind == "hit":
            node["data"]["codeJS"] = (
                "Number(context.payload.x)>=858 && Number(context.payload.x)<1248 "
                "&& Number(context.payload.y)>=412 && Number(context.payload.y)<768"
            )
        elif kind == "go":
            node["data"]["config"]["sceneId"] = PAIRING
        menu["nodes"].append(node)
    next(edge for edge in menu["edges"] if edge["id"] == "opi-menu-refresh")["source"] = "menu-pair-if"
    menu["edges"].extend([
        link("opi-pair-branch", "menu-shutdown-if", "menu-pair-if", "field/elseNode"),
        link("opi-pair-tile", "menu-grid", "menu-pair-bg", "field/render_functions[2][3]"),
        link("opi-pair-label", "menu-pair-bg", "menu-pair-text"),
        dict(id="opi-pair-condition", source="menu-pair-hit", sourceHandle="fieldOutput",
             target="menu-pair-if", targetHandle="fieldInput/condition", type="codeNodeEdge"),
        link("opi-pair-dispatch", "menu-pair-if", "menu-pair-go", "field/thenNode"),
    ])
    scenes.append(local_scene(PAIRING, "Pair Device", PAIRING_VIEW, tap=PAIRING_TAP))


def polish(scenes):
    menu = next(scene for scene in scenes if scene["id"] == MENU)
    tiles = {
        "resume": ("Resume", "Back to the slideshow", "#296354", "#183b3d"),
        "status": ("Status", "Network addresses", "#305272", "#1c344d"),
        "power": ("Screen Off", "Tap the screen to wake", "#5c497b", "#36264d"),
        "wifi": ("Wi-Fi", "Choose a network", "#23636f", "#163b48"),
        "shutdown": ("Power", "Shut down or reboot", "#824957", "#482933"),
        "pair": ("Pair Device", "Set up a passkey", "#3a5889", "#253753"),
    }
    nodes = {node["id"]: node for node in menu["nodes"]}
    for key, (title, detail, top, bottom) in tiles.items():
        nodes[f"menu-{key}-text"]["data"]["config"]["text"] = f"^(42){title}\n^(23){detail}"
        nodes[f"menu-{key}-bg"]["data"]["config"].update(startColor=top, endColor=bottom)
    views = (
        local_scene(STATUS, "SteveOS Device Status", STATUS_VIEW, tap="export function run() {}"),
        wifi_scene(WIFI, "SteveOS Wi-Fi"),
        local_scene(PAIRING, "Pair Device", PAIRING_VIEW, tap=PAIRING_TAP),
    )
    replacements = {scene["id"]: scene for scene in views}
    scenes[:] = [replacements.get(scene["id"], scene) for scene in scenes]


SETUP = "51505150-5150-4515-8515-534554555030"
SETUP_WIFI = "51505150-5150-4515-8515-534554555031"
LOCAL_STATUS = """
function viewStatus(app, action) {
  const result=app.state.steveLocalResponse;
  if (result) {
    frameos.setState("steveLocalResponse",null);
    frameos.setState("steveLocalView",result);
    return result;
  }
  if (visualPress && app.state.steveLocalView && app.state.steveLocalView.step!=="reset")
    return app.state.steveLocalView;
  const status=postJson(action);
  frameos.setState("steveLocalView",status);
  return status;
}
"""
SETUP_VIEW = (DRAW.replace("hold=false", "hold=true") + LOCAL_STATUS + """
export function get(app) {
  beginView(app);
  const s=viewStatus(app,"setup-status");
  if (!s) {
    frameos.setNextSleep(2);
    return page("Set up Steve",text(32,180,28,"Waiting for setup controls."));
  }
  if (s.complete) return page("Setup complete",text(32,180,28,"Tap to start the slideshow."));
  const message={
    name:s.name, wifi:"Choose a network, use Ethernet, or tap Next to continue offline.",
    timezone:"Local time: "+s.time+(s.clockSynced?"":" (clock has not synchronized)"),
    weather:s.location?s.location.label:(s.city||"Enter a city or tap Next to skip."),
    review:s.name+"  \u00b7  "+s.timezone+"  \u00b7  "+(s.location?s.location.label:"Weather off")
  }[s.step];
  let body=KEYBOARD_HINT+fitText(32,174,1216,33,s.title)+fitText(32,221,1216,25,message,"#b8d1e9");
  if (s.message) body+=fitText(32,655,1216,24,s.message,"#fbbf80");
  const flash=keyFlash(app,s);
  if(flash) frameos.setNextSleep(1);
  for(const [x,y,w,h,label,selected] of s.buttons) {
    const pressed=flash?.[0]===x && flash?.[1]===y;
    const focused=s.keyboardFocus?.[0]===x && s.keyboardFocus?.[1]===y;
    body+=button(x,y,w,h,label,pressed?"#506f99":selected?"#3d6695":undefined,undefined,true,focused);
  }
  return page("Setup  "+s.number+" / 5",body);
}
""").replace('button(1000,25,248,64,"Back to Menu")', '""').replace("KEYBOARD_HINT", KEYBOARD_HINT)
SETUP_TAP = REQUEST + """
export function run(app, context) {
  const x=Math.floor(Number(context.payload.x)), y=Math.floor(Number(context.payload.y));
  frameos.setState("steveLocalView",null);
  frameos.setState("steveLocalResponse",null);
  const result=request("setup-tap","?x="+x+"&y="+y,18000);
  if (result?.buttons || result?.complete) frameos.setState("steveLocalResponse",result);
}
"""

SETUP_KEY = KEYBOARD_REQUEST + """
export function run(app, context) {
  const input=INPUT;
  if (!input) return;
  frameos.setState("stevePress",null);
  frameos.setState("steveLocalView",null);
  frameos.setState("steveLocalResponse",null);
  const result=keyboardRequest("setup-key",input);
  if (result?.buttons || result?.complete) frameos.setState("steveLocalResponse",result);
}
""".replace("INPUT", KEYBOARD_INPUT)


def add_wizard(scenes):
    wizard = local_scene(SETUP, "SteveOS First-Time Setup", SETUP_VIEW, tap=SETUP_TAP, keyboard=SETUP_KEY)
    next(node for node in wizard["nodes"] if node["id"] == "back-hit")["data"]["codeJS"] = "false"
    wifi = wifi_scene(SETUP_WIFI, "Setup Wi-Fi", SETUP, setup=True)
    scenes[:] = [scene for scene in scenes if scene["id"] not in (SETUP, SETUP_WIFI)]
    scenes.extend((wizard, wifi))


# Only the Volume page and its V shortcut use this route. Skip textInput and
# repeats so that one physical M press can never undo its own mute.
VOLUME_INPUT = """((p) => {
  if (context.event!=="keyDown" || !p || p.alt || p.meta || p.ctrl || p.repeat) return null;
  const key=String(p.key).toLowerCase();
  if (s.step==="settings")
    return key==="v" && s.buttons?.some(b=>b[4]==="Volume") ? {text:"v"} : null;
  if (key==="m") return {text:"m"};
  return ["Tab","Enter","Escape","ArrowUp","ArrowDown","ArrowLeft","ArrowRight"].includes(p.key)
    ? {key:p.key,shift:Boolean(p.shift)} : null;
})(context.payload)"""

SETTINGS_KEY_GATE = """((s) => s?.step==="volume" || s?.step==="settings"
  ? Boolean(VOLUME_INPUT)
  : ["matter-names","matter-edit"].includes(s?.step) && Boolean(KEYBOARD_INPUT)
)(state.steveLocalResponse || state.steveLocalView)""".replace("VOLUME_INPUT", VOLUME_INPUT).replace(
    "KEYBOARD_INPUT", KEYBOARD_INPUT)

SETTINGS_KEY = KEYBOARD_REQUEST + """
export function run(app, context) {
  const s=app.state?.steveLocalResponse || app.state?.steveLocalView;
  const volume=s?.step==="volume" || s?.step==="settings";
  const input=volume ? VOLUME_INPUT : KEYBOARD_INPUT;
  if (!input) return;
  frameos.setState("stevePress",null);
  frameos.setState("steveLocalView",null);
  frameos.setState("steveLocalResponse",null);
  const result=keyboardRequest(volume?"settings-volume-key":"settings-matter-key",input);
  if (result?.buttons) frameos.setState("steveLocalResponse",result);
}
""".replace("VOLUME_INPUT", VOLUME_INPUT).replace("KEYBOARD_INPUT", KEYBOARD_INPUT)

SETTINGS_SCENE = "51505150-5150-4515-8515-534554555032"
SETTINGS_WIFI = "51505150-5150-4515-8515-534554555033"
CSMP_SCENE = "51505150-5150-4515-8515-43534d503031"
STARTUP_PREVIEW_CHECK = r"""
function startupPreviewAvailable(data) {
  const encoded=data?.previewBase64;
  return data?.step==="startup" && typeof encoded==="string" && encoded.length>=16 &&
    encoded.length<=131072 && encoded.length%4===0 && /^\/9j\/[A-Za-z0-9+/]*={0,2}$/.test(encoded);
}
"""
SETTINGS_VIEW = DRAW + LOCAL_STATUS + STARTUP_PREVIEW_CHECK + """
function volumePage(s) {
  const audio=s.audio;
  const level=audio?.volume ?? 0;
  const muted=audio?.muted;
  const accent=!audio?"#8fa4bf":muted?"#f8c17d":"#83e1c4";
  const output=audio?.available?audio.output:"No output detected";
  const [left,top,width,height]=s.track;
  const right=left+width;
  const center=top+height/2;
  const knob=left+width*level/100;
  const preview=audio && visualPress && visualPress[0]>=left && visualPress[0]<right &&
    visualPress[1]>=top && visualPress[1]<top+height;
  let body='<rect x="32" y="146" width="1216" height="468" rx="26" fill="#111d33" stroke="#344b67" stroke-width="2"/>';
  body+='<path d="M74 228 H94 L122 204 V276 L94 252 H74 Z" fill="'+accent+'"/>';
  if(!audio || muted || !level)
    body+='<path d="M135 226 L163 254 M163 226 L135 254" stroke="'+accent+'" stroke-width="6"/>';
  else
    body+='<path d="M136 222 Q153 240 136 258 M149 209 Q178 240 149 271" fill="none" stroke="'+accent+'" stroke-width="6"/>';
  body+=text(190,269,82,audio?level+"%":"--",accent);
  if(muted || (audio && !level))
    body+=text(460,255,34,muted?"Muted":"Silent",accent);
  body+=text(1212,212,22,"Audio output","#b8d1e9","end")+
    fitText(1212,261,540,34,audio?output:"Unavailable",audio?.available?"#f8fafc":"#f8c17d",21,"end");
  body+=`<rect x="${left}" y="${center-11}" width="${width}" height="22" rx="11" fill="#3c526f"/>`;
  if(audio) {
    if(level>0) body+=`<rect x="${left}" y="${center-11}" width="${knob-left}" height="22" rx="11" fill="${accent}"/>`;
    body+=`<circle cx="${knob}" cy="${center}" r="20" fill="#f8fafc" stroke="${accent}" stroke-width="5"/>`;
    if(preview) body+=`<circle cx="${visualPress[0]}" cy="${center}" r="23" fill="none" stroke="#f8fafc" stroke-width="3"/>`;
    body+=text(left,center+56,21,"0%","#b8d1e9")+
      text(640,center+56,22,"Tap the bar to set volume","#b8d1e9","middle")+
      text(right,center+56,21,"100%","#b8d1e9","end");
  }
  for(const [x,y,w,h,label,selected,disabled] of s.buttons) {
    const focused=s.keyboardFocus?.[0]===x && s.keyboardFocus?.[1]===y;
    const fill=disabled?"#28354b":selected?"#764b31":w===110?"#305477":"#213955";
    const color=disabled?"#9cacc2":"#f8fafc";
    body+=button(x,y,w,h,w===110?"":label,fill,color,!disabled,focused);
    if(w===110) {
      const cx=x+w/2, cy=y+h/2;
      body+=`<path d="M${cx-19} ${cy} h38${label==="+"?" m-19 -19 v38":""}" stroke="${color}" stroke-width="6"/>`;
    }
  }
  const note=s.message || (!audio?"Volume controls unavailable. Retrying automatically.":
    !audio.available?"No playback device detected. Your settings will apply when one is available.":
    muted?"Sound stays muted when you change the level. Select Unmute to hear it.":
    !level?"Raise the volume to hear sound.":"Changes are saved automatically for the next Caribou sound.");
  body+=fitText(32,657,1216,24,note,s.message || !audio?.available?"#f8c17d":"#b8d1e9");
  body+=text(1248,710,22,"Arrow keys adjust the volume  \u00b7  M toggles mute","#b8d1e9","end")+
    text(1248,744,22,"Tab selects  \u00b7  Enter confirms  \u00b7  Esc returns","#b8d1e9","end");
  return page("Volume",body,undefined,false,5);
}

const startupBackdrop='<rect width="1280" height="255" fill="#080f20"/>'+
  '<rect y="649" width="1280" height="151" fill="#080f20"/>'+
  '<rect y="255" width="32" height="394" fill="#080f20"/>'+
  '<rect x="732" y="255" width="548" height="394" fill="#080f20"/>';
const panelImageBoxes={photos:[656,279,592,333],remote:[850,254,398,391]};
function panelBackdrop(box) {
  const [x,y,w,h]=box;
  const rect=(left,top,width,height)=>
    '<rect x="'+left+'" y="'+top+'" width="'+width+'" height="'+height+'" fill="#080f20"/>';
  return rect(0,0,1280,y)+rect(0,y+h,1280,800-y-h)+rect(0,y,x,h)+rect(x+w,y,1280-x-w,h);
}
function startupLabel(label,y,maxSize,color) {
  const value=String(label || "");
  const size=Math.max(18,Math.min(maxSize,Math.floor(684/(0.62*Math.max(1,value.length)))));
  return text(32,y,size,value,color);
}
// The handle pivots in place. The clapper trails the swing, and the sound
// strokes stay outside the swinging bell. All motion decays on elapsed time.
function bellMotion(app,s,cue) {
  const now=Date.now();
  const prior=app.state.caribouBell;
  let motion=prior;
  if(s.step!=="about") motion=null;
  else if(cue==="ring" || cue==="quote")
    motion={start:now,big:cue==="quote"};
  if(!motion) {
    if(prior) frameos.setState("caribouBell",null);
    return null;
  }
  const age=(now-motion.start)/1000, duration=motion.big?1.25:0.74;
  if(age<0 || age>=duration) {
    frameos.setState("caribouBell",null);
    return null;
  }
  if(motion!==prior) frameos.setState("caribouBell",motion);
  const gain=(1-age/duration)**1.5, phase=age*(motion.big?21:17);
  const angle=(motion.big?0.49:0.245)*gain*Math.cos(phase);
  const c=Math.cos(angle), d=Math.sin(angle);
  const transform=[c,d,-d,c,1108*(1-c)+533*d,533*(1-c)-1108*d];
  return {matrix:transform.map(v=>v.toFixed(5)).join(" "),
          offset:Math.round(15*gain*Math.sin(phase-0.9)),
          flash:motion.big && gain>0.15};
}
function aboutBody(s,motion) {
  const gold="#ffbf70";
  let body=text(48,175,46,s.title,"#ffe9c7")+
    text(1232,171,22,s.osVersion || "","#a5bfd9","end")+
    '<path d="M290 161H935" stroke="#344b67" stroke-width="2"/>';
  for(const [x,y,label,style] of s.story) {
    const emphasis=style==="bold" || style==="final";
    const color=emphasis?gold:style==="italic"?"#92dfc9":"#edf3fb";
    // The frame has the regular face only. Slant around the baseline and
    // thicken the glyphs directly so the emphasis survives a font fallback.
    const attrs=emphasis?' stroke="'+color+'" stroke-width="1"':
      style==="italic"?' transform="matrix(1 0 -0.18 1 '+(0.18*y)+' 0)"':"";
    body+='<text x="'+x+'" y="'+y+'" font-family="sans-serif" font-size="'+
      (style==="final"?29:24)+'" fill="'+color+'"'+attrs+'>'+escape(label)+'</text>';
  }
  // A little brass cowbell beside the last line.
  if(motion) body+='<g transform="matrix('+motion.matrix+')">';
  body+=
    '<path d="M1089 557L1086 542Q1084 528 1098 525L1112 522Q1126 519 1129 533L1132 548" fill="none" stroke="#ffc66d" stroke-width="8"/>'+
    '<path d="M1081 555L1129 545Q1148 541 1157 559L1190 626L1070 651L1070 577Q1070 558 1081 555Z" fill="#ffbb55"/>'+
    '<path d="M1129 545Q1148 541 1157 559L1190 626L1157 633Z" fill="#db761f"/>'+
    '<path d="M1086 569L1102 566L1098 617L1084 620Z" fill="#ffdf99"/>'+
    '<path d="M1070 651Q1120 622 1190 626Q1139 657 1070 651Z" fill="#5f351d" stroke="#ffc66d" stroke-width="4"/>'+
    '<circle cx="'+(1135+(motion?.offset??0))+'" cy="644" r="11" fill="#f59a35"/>';
  if(motion) body+='</g>';
  if(motion?.flash) body+='<path d="M1022 540L1003 519M1203 570L1235 562" fill="none" stroke="#ffe9c7" stroke-width="5"/>';
  return body+'<path d="M1043 568L1020 556M1038 591L1009 593M1171 533L1184 511M1185 550L1209 536" fill="none" stroke="'+(motion?"#ffce80":"#92dfc9")+'" stroke-width="5"/>';
}
function accessField(s) {
  // Keep the revealed entry out of FrameOS state, including cached tap results.
  const value=s.accessVisible && s.accessLength ? postJson("settings-access-view")?.entry : null;
  const shown=typeof value==="string" ? value : "*".repeat(Math.min(128,s.accessLength||0));
  // Keep the most recently typed characters visible even for a long passphrase.
  const glyphs=Array.from(shown);
  let start=glyphs.length, width=0;
  while(start>0 && width+glyphAdvance(glyphs[start-1])*24<=625) {
    width+=glyphAdvance(glyphs[--start])*24;
  }
  const tail=(start?"\u2026":"")+glyphs.slice(start).join("").replaceAll(" ", "\u00a0");
  return '<rect x="32" y="305" width="934" height="60" rx="12" fill="#111d33" stroke="#344b67" stroke-width="2"/>'+
    text(287,343,24,tail);
}
function startupBody(s,previewAvailable) {
  let body=startupLabel(s.previewGroup,174,25,"#b8d1e9")+
    startupLabel(s.previewTitle,222,34)+
    '<rect x="31" y="254" width="702" height="396" fill="'+(previewAvailable?"none":"#111d33")+'" stroke="#344b67" stroke-width="2"/>';
  if(!previewAvailable) body+=text(52,301,26,"Preview unavailable","#b8d1e9");
  if(s.previewPage) body+='<text x="382" y="718" text-anchor="middle" font-family="sans-serif" font-size="26" fill="#b8d1e9">'+escape(s.previewPage)+'</text>';
  if(s.message) body+=startupLabel(s.message,778,24,"#fbbf80");
  return body;
}
// On a timer, reuse the addresses and controls. The normal settings bridge
// starts a new Python process and is only needed for navigation and edits.
function networkTick(app,last) {
  if(visualPress || Date.now()<last.signalDue) return last;
  let reading=null;
  try {
    const r=frameos.httpRequest("http://127.0.0.1:5151/internal/wifi-strength",{method:"GET",timeoutMs:900});
    if(r.status===200) reading=JSON.parse(r.body);
  } catch (_) { /* A failed sample must not leave a stale signal on screen. */ }
  const wifiStrength={...last.wifiStrength,connected:reading?.connected??null,percent:reading?.percent??null};
  const next={...last,wifiStrength,signalDue:Date.now()+5000};
  frameos.setState("steveLocalView",next);
  return next;
}
function wifiPanel(signal) {
  const p=signal.percent, valid=signal.connected===true && Number.isInteger(p) && p>=0 && p<=100;
  const caption=signal.connected===false?"Not connected":valid?"Connected":"Signal unavailable";
  const ink="#92dfc9", track="#425976";
  let body='<rect x="660" y="340" width="588" height="124" rx="18" fill="#111d33" stroke="#344b67" stroke-width="2"/>'+
    text(684,394,29,"Wi-Fi signal")+text(684,432,22,caption,valid?ink:"#fbbf80");
  if(!valid) return body+text(1096,419,48,"\u2014","#b8d1e9","middle");
  if(signal.style==="percent") return body+text(1096,423,58,p+"%",ink,"middle");
  if(signal.style==="bar") {
    body+='<rect x="964" y="387" width="256" height="30" rx="8" fill="'+track+'"/>';
    if(p>0) body+='<rect x="964" y="387" width="'+(256*p/100)+'" height="30" rx="8" fill="'+ink+'"/>';
    return body;
  }
  for(let i=0;i<5;i++) {
    const h=16+15*i;
    body+='<rect x="'+(988+45*i)+'" y="'+(440-h)+'" width="32" height="'+h+'" rx="5" fill="'+(p>i*20?ink:track)+'"/>';
  }
  return body;
}
export function get(app) {
  beginView(app);
  const response=app.state.steveLocalResponse;
  const last=response || app.state.steveLocalView;
  // Use the cached page during motion. Only a new tap response carries a cue.
  const s=(!response && last?.step==="status" && last.wifiStrength)
    ? networkTick(app,last) : (!response && app.state.caribouBell && last?.step==="about")
    ? last : viewStatus(app,"settings-status");
  const previewAvailable=startupPreviewAvailable(last) && s?.step==="startup" &&
    last.previewBase64===s.previewBase64;
  const panelBox=s && panelImageBoxes[s.step];
  const panelAvailable=panelBox && s.hasPanelImage && last?.step===s.step && last.hasPanelImage;
  if(!s) return page("Settings",text(32,180,29,"Settings unavailable. Try opening the panel again."));
  if(s.step==="volume") return volumePage(s);
  const motion=bellMotion(app,s,response?.bellCue);
  let body=s.step==="about"?aboutBody(s,motion):s.step==="startup"?startupBody(s,previewAvailable):
    fitText(32,174,s.step==="weather"?608:1216,34,s.title)+fitText(32,222,1216,25,s.description,"#b8d1e9");
  if(s.organized) {
    body+='<path d="M32 456H1248" stroke="#344b67"/>'+
      text(32,495,24,s.step==="csmp"?"Access & backups":"Reset this frame","#92dfc9");
  }
  if(s.step==="smart-home") {
    const color=s.matterState==="paired"?"#92dfc9":s.matterState==="paused"?"#fbbf80":"#acd5ff";
    body+='<rect x="32" y="250" width="1216" height="395" rx="22" fill="#111d33" stroke="#344b67" stroke-width="2"/>'+
      '<circle cx="68" cy="300" r="9" fill="'+color+'"/>'+
      fitText(92,311,680,31,s.matterHeading,color);
    if(s.matterState==="paired")
      body+=fitText(60,361,1150,27,s.controllers.join("   \u00b7   ") || "Matter network","#ffffff");
    if(s.matterMatrix) {
      const scale=Math.floor(350/(s.matterMatrix.length+8));
      const side=scale*(s.matterMatrix.length+8);
      body+=drawQR(s.matterMatrix,Math.round(1030-side/2),Math.round(447-side/2),scale);
    }
  }
  if(s.step==="calendar-guide" && s.calendarMatrix) {
    const scale=Math.floor(382/(s.calendarMatrix.length+8));
    const side=scale*(s.calendarMatrix.length+8);
    body+=drawQR(s.calendarMatrix,Math.round(1060-side/2),Math.round(447-side/2),scale);
  }
  if(s.step==="matter-edit") {
    body+='<rect x="32" y="252" width="1216" height="78" rx="15" fill="#111d33" stroke="#7baadd" stroke-width="2"/>'+
      fitText(54,301,965,31,s.matterName ? s.matterName.replaceAll(" ", "\u00a0") : "Enter a name",
              s.matterName?"#f8fafc":"#92a5bd")+
      text(1224,300,22,s.nameBytes+" / 32 bytes","#92dfc9","end");
  }
  if(s.step==="access-mode") body+=accessField(s);
  if(s.step==="calendar-connect")
    body+='<rect x="32" y="325" width="1216" height="43" rx="12" fill="#111d33" stroke="#344b67" stroke-width="2"/>';
  for(const [x,y,label,width] of s.lines || [])
    body+=fitText(x,y,width??(1248-x),23,label,"#b8d1e9");
  if(s.wifiStrength) {
    body+=wifiPanel(s.wifiStrength);
    if(!s.signalDue) frameos.setState("steveLocalView",{...s,signalDue:Date.now()+5000});
  }
  const drive=s.driveSummary;
  if(drive) {
    body+=fitText(32,378,420,30,drive.label);
    if(drive.percent==null) {
      body+=text(32,434,24,"No mounted filesystem usage","#b8d1e9");
    } else {
      const used=drive.percent;
      const alertColor="#ff6464";
      const usedColor="#ff850a", freeColor=drive.warning?alertColor:"#77a8d8";
      if(drive.warning) {
        body+=fitText(490,360,750,25,drive.warning,alertColor);
        for(const row of drive.lowRows || [])
          body+=`<circle cx="474" cy="${392+43*row}" r="6" fill="${alertColor}"/>`;
        // Keep the alert visible even when no free arc remains.
        body+=`<circle cx="231" cy="506" r="89" fill="none" stroke="${alertColor}" stroke-width="4"/>`;
      }
      if(used===0 || used===100) {
        body+=`<circle cx="231" cy="506" r="74" fill="none" stroke="${used===0?freeColor:usedColor}" stroke-width="18"/>`;
      } else {
        const angle=2*Math.PI*used/100;
        const x=231+74*Math.sin(angle), y=506-74*Math.cos(angle);
        body+=`<path d="M231 432 A74 74 0 ${used>50?1:0} 1 ${x} ${y}" fill="none" stroke="${usedColor}" stroke-width="18"/>`;
        body+=`<path d="M${x} ${y} A74 74 0 ${used<50?1:0} 1 231 432" fill="none" stroke="${freeColor}" stroke-width="18"/>`;
      }
      body+=text(231,517,34,drive.percent+"%","#f8fafc","middle");
      body+=text(231,620,23,drive.usage,"#b8d1e9","middle");
      body+=text(231,648,20,"Mounted filesystems","#b8d1e9","middle");
    }
  }
  if(s.step==="timezone") body+=text(32,594,25,"Local time: "+s.time,"#b8d1e9");
  if(s.step==="settings") {
    if(s.buttons.some(b=>b[4]==="Volume"))
      body+=text(965,66,22,"Press V for volume","#b8d1e9","end");
    if(s.organized) body+=text(52,645,23,"Keep photos","#b8d1e9")+text(670,645,23,"Delete all photos","#ffb4aa");
    else body+=text(52,525,23,"Keep Photos","#b8d1e9")+text(470,525,23,"Delete Photos","#ffb4aa");
    body+=text(32,750,24,s.osVersion || "SteveOS version unavailable","#b8d1e9");
  }
  if(s.step==="reset") {
    body='<rect width="1280" height="800" fill="#000" opacity=".65"/>'+
         '<rect x="96" y="142" width="1088" height="544" rx="24" fill="#17263c" stroke="#506f99" stroke-width="2"/>'+
         text(128,211,38,s.title)+text(128,273,28,s.description)+
         text(128,335,26,"Your administrator password, frame name, saved Wi-Fi networks,","#b8d1e9")+
         text(128,376,26,"time zone, weather settings, and other saved settings will be erased.","#b8d1e9");
    if(!s.keepPhotos) body+=text(128,437,30,"YOUR PHOTOS WILL BE DELETED","#ffb4aa");
    body+=text(128,486,25,"Steve will restart and ask you to create an administrator password.","#b8d1e9");
  }
  if(s.step==="weather") body+=fitText(32,254,1216,25,s.location?.label || s.city || "Enter a city to search.","#b8d1e9");
  if(s.message && s.step!=="startup") {
    if(s.step==="reset") body+=text(128,550,25,s.message,"#fbbf80");
    else if(s.organized) body+=fitText(32,707,s.step==="settings"?938:1216,24,s.message,"#fbbf80");
    else if(s.controlMenu || s.step==="weather") body+=fitText(32,792,1216,21,s.message,"#fbbf80");
    else body+=fitText(32,655,1216,24,s.message,"#fbbf80");
  }
  const flash=keyFlash(app,s);
  for(const [x,y,w,h,label,selected,disabled] of s.buttons) {
    const pressed=flash?.[0]===x && flash?.[1]===y;
    const focused=s.keyboardFocus?.[0]===x && s.keyboardFocus?.[1]===y;
    const destructive=s.organized && s.step==="settings" && label==="Full System Reset";
    body+=button(x,y,w,h,label,disabled?"#2c3340":pressed?"#506f99":selected?"#3d6695":destructive?"#773740":undefined,
                 disabled?"#a6afbf":undefined,!disabled,focused);
  }
  const pending=(panelBox && s.hasPanelImage && !panelAvailable) || (!previewAvailable && startupPreviewAvailable(s));
  const wake=motion?0.04:pending?0.1:s.countdownRefresh??(flash?1:
    s.wifiStrength?(s.signalDue?Math.max(0.05,(s.signalDue-Date.now())/1000):5):null);
  const header={about:"About",startup:"Startup Screen",status:"Status",csmp:"CSMP",more:"More Controls",calendar:"Calendar","calendar-guide":"Calendar","calendar-connect":"Calendar"}[s.step] || "Settings";
  const backdrop=previewAvailable?startupBackdrop:panelAvailable?panelBackdrop(panelBox):undefined;
  return page(header,body,backdrop,s.stayOpen===true,wake);
}
"""
SETTINGS_TAP = SETUP_TAP.replace("setup-tap","settings-tap")
SETTINGS_OPEN = REQUEST + """export function run() {
  frameos.setState("steveLocalView",null);
  frameos.setState("steveLocalResponse",null);
  const result=request("settings-open");
  if (result?.buttons) frameos.setState("steveLocalResponse",result);
}"""



UPDATES_SCENE = "51505150-5150-4515-8515-555044415445"
UPDATES_VIEW = DRAW.replace('"Back to Menu"', '"Close"') + LOCAL_STATUS + """
function updateSummary(u) {
  const labels={idle:"Waiting for the first check",checking:"Checking for updates",installing:"Installing updates",
    queued:"Request queued",pending:"Updates available",current:"Debian security updates current",scheduled:"Update scheduled",
    review:"Review required",reboot:"Restart required",error:"Update needs attention",unavailable:"Service unavailable"};
  const color=u.attention || u.rebootRequired || u.state==="unavailable" ? "#ffc271" :
    u.state==="current" ? "#92dfc9" : "#acd5ff";
  let out='<rect x="32" y="254" width="1216" height="316" rx="22" fill="#111d33" stroke="#344b67" stroke-width="2"/>'+
    '<circle cx="69" cy="302" r="9" fill="'+color+'"/>'+
    fitText(94,313,785,34,labels[u.state] || "Update status",color);
  if(Number.isInteger(u.available) && (u.lastCheck || u.available>0))
    out+=fitText(1218,312,320,25,u.available+" available","#f8fafc",18,"end");
  // Two lines keep the explanation readable even when a source check fails.
  let words=String(u.message||"").split(" "), line="";
  while(words.length && (line+" "+words[0]).length<=70) line+=(line?" ":"")+words.shift();
  out+=fitText(60,368,1158,24,line,"#e2e8f0")+fitText(60,404,1158,24,words.join(" "),"#e2e8f0");
  out+='<path d="M60 437H1220 M632 466V544" stroke="#344b67" stroke-width="2"/>'+
    text(60,486,22,"Last check","#92aeca")+text(662,486,22,"Next run","#92aeca")+
    fitText(60,533,550,29,u.lastCheck || "No check recorded","#f8fafc")+
    fitText(662,533,554,29,u.nextRun || "No time set","#f8fafc");
  if(u.rebootRequired) out+=text(32,612,24,"Restart required. Choose Reboot from the Power menu when ready.","#ffc271");
  return out;
}
function updateTime(s) {
  let out="";
  for(const [x,w,title,value] of [[32,536,"Date",s.date],[588,320,"Hour (24h)",s.hour],[928,320,"Minute",s.minute]]) {
    out+=text(x+w/2,309,24,title,"#92dfc9","middle")+
      '<rect x="'+x+'" y="350" width="'+w+'" height="86" rx="14" fill="#111d33"/>'+
      fitText(x+w/2,404,w-182,w>400?30:38,value,"#f8fafc",20,"middle");
  }
  return out;
}
export function get(app) {
  beginView(app);
  const s=viewStatus(app,"settings-updates-status");
  if(!s?.update) return page("Settings",text(32,180,28,"Updates unavailable. Close and reopen this panel."),
                            undefined,true,5);
  let body=fitText(32,174,1216,34,s.title)+fitText(32,222,1216,25,s.description,"#b8d1e9")+
    (s.step==="update-time"?updateTime(s):updateSummary(s.update));
  if(s.message) body+=fitText(32,653,1216,24,s.message,"#ffc271");
  for(const [x,y,w,h,label,selected,disabled] of s.buttons) {
    const focus=s.keyboardFocus?.[0]===x && s.keyboardFocus?.[1]===y;
    body+=button(x,y,w,h,label,disabled?"#222f42":selected?"#2d7167":undefined,
                 disabled?"#98a7bb":undefined,!disabled,focus);
  }
  return page("Settings",body,undefined,true,s.countdownRefresh);
}
"""


WEATHER_DETAIL = "51505150-5150-4515-8515-574541544852"
CALENDAR_SCENE = "51505150-5150-4515-8515-43414c454e44"
ACCESS_SCENE = "51505150-5150-4515-8515-414343455353"
WEATHER_BODY = """
function forecastLabel(x,description) {
  const words=String(description||"Conditions unavailable").trim().split(" ").filter(Boolean);
  const width=line=>Array.from(line).reduce((sum,g)=>sum+glyphAdvance(g),0);
  for(let size=21;size>=16;size--){
    const rows=[];
    for(const word of words) {
      const last=rows.length-1;
      if(last<0 || width(rows[last]+" "+word)*size>200) rows.push(word);
      else rows[last]+=" "+word;
    }
    if(size>16 && (rows.length>3 || rows.some(line=>width(line)*size>200))) continue;
    if(rows.length>3) rows.splice(2,rows.length-2,rows.slice(2).join(" "));
    return rows.map((line,i)=>fitText(x,527+24*i,200,size,line,"#b8d1e9",16)).join("");
  }
}
function weatherBody(data) {
  if (!data?.weather) return text(32,189,32,"Current conditions are unavailable.");
  const w=data.weather;
  const unit=data.units==="celsius"?"C":"F";
  const temp=value=>typeof value==="number"&&Number.isFinite(value)
    ? Math.round(unit==="C"?(value-32)*5/9:value)+"\u00b0"+unit : "\u2014";
  let body=fitText(32,182,1216,34,data.location)+text(32,228,24,"Current conditions","#b8d1e9");
  const icons=typeof icon==="function";
  body+=text(32,318,65,temp(w.temperatureF));
  if (icons && w.condition) body+=icon(w.condition,254,257,data.isDay!==false,data.moonPhase,data.southernHemisphere);
  body+=fitText(icons?360:260,305,icons?888:988,33,w.description);
  body+=text(32,387,32,"5-day forecast");
  const days=data.forecastDays || [];
  if (!days.some(day=>day.highF!=null || day.lowF!=null)) {
    body+=text(32,482,25,"Forecast unavailable. Check again after the next weather refresh.","#b8d1e9");
  } else {
    for (const [index,day] of days.slice(0,5).entries()) {
      const x=32+index*246;
      body+=`<rect x="${x}" y="414" width="232" height="284" rx="16" fill="#111d33"/>`;
      body+=text(x+16,458,26,day.day);
      if (day.condition && icons) body+=icon(day.condition,x+133,429,true);
      body+=forecastLabel(x+16,day.description);
      body+=text(x+16,624,27,"High  "+temp(day.highF))+text(x+16,671,25,"Low   "+temp(day.lowF),"#b8d1e9");
    }
  }
  if (data.sourceLabel) body+=fitText(32,729,1216,22,data.sourceLabel,"#b8d1e9");
  return body;
}
"""

WEATHER_DETAIL_VIEW = DRAW.replace('"Back to Menu"', '"Close"') + WEATHER_BODY + """
export function get(app) {
  beginView(app);
  let data;
  try { data=frameos.fetchJson("http://127.0.0.1:5151/internal/weather"); } catch (_) {}
  frameos.setNextSleep(60);
  return page("Weather",weatherBody(data),undefined,true);
}
"""

# This runs inside the slideshow's own render path. It never dispatches an
# event from a timer or a background process to take control of another scene.
HOUR_SLOT = """
const hourStart = now => now - new Date(now).getMinutes() * 60000 - now % 60000;
"""
HOURLY_CHECK = HOUR_SLOT + """
export function run(app) {
  const now=Date.now(), hour=hourStart(now), last=Number(app.state.caribouHour);
  const card=app.state.caribouForecast;
  if (app.state.navCommand==="hold" && app.state.updateDecision)
    frameos.setState("updateDecision",{});
  if (card && !app.state.navCommand && card.until>now && card.until<=now+FORECAST_MS) return;
  if (card) frameos.setState("caribouForecast",null);
  if (last===hour) return;
  frameos.setState("caribouHour",hour);
  // Opening, returning from another scene, a user swipe, or a missed hour
  // should show a photo immediately. Never queue or replay missed forecasts.
  if (app.state.navCommand || !app.state.weatherEnabled || hour-last!==3600000 || now-hour>=60000) return;
  try {
    const response=frameos.httpRequest("http://127.0.0.1:8788/display-status",{method:"GET",timeoutMs:1200});
    if (response.status!==200 || JSON.parse(response.body).allowForecast!==true) return;
    const data=frameos.fetchJson("http://127.0.0.1:5151/internal/weather");
    if (data?.enabled===true && data.hourlyForecastEnabled!==false && Number.isFinite(data.weather?.temperatureF)) {
      frameos.setState("caribouForecast",{until:Date.now()+FORECAST_MS,data});
    }
  } catch (_) { /* Keep showing photos if local weather or display status is unavailable. */ }
}
""".replace("FORECAST_MS", str(HOURLY_FORECAST_SECONDS * 1000))
HOURLY_WAKE = HOUR_SLOT + """
export function run(app) {
  // The visible clock already requests a frame at every minute boundary.
  // With the clock hidden a photo can span an hour, so cap just that sleep.
  if (app.state.clockBounds) return;
  const now=Date.now(), boundary=app.state.weatherEnabled ? hourStart(now)+3600000 : Infinity;
  // Bound the delay for a decision on long slides without advancing the photo.
  const next=Math.min(boundary,app.state.updateDecision ? now+60000 : Infinity);
  if (next < app.state.photoDueAt) frameos.setNextSleep(Math.max(0.2,(next-now)/1000));
}
"""
HOURLY_VIEW = DRAW.replace('"Back to Menu"', '"Close"') + WEATHER_BODY + """
export function get(app) {
  const card=app.state.caribouForecast;
  frameos.setNextSleep(Math.max(0.2,(card.until-Date.now())/1000));
  return page("Weather",weatherBody(card.data)+
    fitText(398,66,570,22,"Hourly forecast \u00b7 Resumes after FORECAST_SECONDS seconds","#b8d1e9"));
}
""".replace("FORECAST_SECONDS", str(HOURLY_FORECAST_SECONDS))


def add_hourly_weather(scenes, overlay_source=None):
    """Install automatic weather and gesture routing on an existing Caribou slideshow."""
    slide = next(scene for scene in scenes if scene["id"] == SLIDESHOW)
    detail = next(scene for scene in scenes if scene["id"] == WEATHER_DETAIL)
    # The image builder installs the new widget overlay after building the
    # scene graph. Live updates already have the correct overlay in the graph.
    overlay = overlay_source or slide["apps"]["steveWeatherOverlay"]["sources"]["app.js"]
    icons = "function cloud" + overlay.split("function cloud", 1)[1].split("function analogFace", 1)[0]
    detail["apps"]["steveLocalView"]["sources"]["app.js"] = icons + WEATHER_DETAIL_VIEW
    nodes, edges = slide["nodes"], slide["edges"]
    index = {node["id"]: node for node in nodes}

    def install(keyword, body, output=False):
        cfg = {"name": keyword, "category": "data" if output else "logic", "version": "1.0.0",
               "fields": [], "output": [{"name": "image", "type": "image"}] if output else []}
        slide["apps"][keyword] = {**cfg, "sources": {"config.json": json.dumps(cfg), "app.js": body}}

    install("caribouForecastCheck", HOURLY_CHECK)
    install("caribouForecastBoundary", HOURLY_WAKE)
    install("caribouForecastView", icons + HOURLY_VIEW, True)
    install("caribouForecastClose", 'export function run() { frameos.setState("caribouForecast",null); }')
    if "forecast-check" in index:
        return

    def app(name, keyword, **config):
        nodes.append({"id": name, "type": "app", "data": {"keyword": keyword, "config": config}})

    def branch(name, test, yes, no=None):
        app(name, "logic/ifElse")
        nodes.append({"id": name+"-test", "type": "code", "data": {"code": "", "codeJS": test,
                      "codeArgs": [], "codeOutputs": [{"name": "condition", "type": "boolean"}]}})
        edges.append(dict(id=name+"-condition", source=name+"-test", sourceHandle="fieldOutput",
                          target=name, targetHandle="fieldInput/condition", type="codeNodeEdge"))
        edges.append(link(name+"-yes", name, yes, "field/thenNode"))
        if no:
            edges.append(link(name+"-no", name, no, "field/elseNode"))

    def redirect(edge_id, old, new):
        edge = next(edge for edge in edges if edge["id"] == edge_id)
        if edge["target"] != old:
            raise ValueError(f"Unexpected slideshow routing for {edge_id}")
        edge["target"] = new

    for key, kind, default in (("caribouHour", "float", "0"), ("caribouForecast", "json", "null")):
        slide["fields"].append(dict(name=key, label=key, type=kind, access="private", persist="memory", value=default))
    app("forecast-check", "caribouForecastCheck")
    app("forecast-boundary", "caribouForecastBoundary")
    app("forecast-data", "caribouForecastView")
    app("forecast-image", "render/image", placement="stretch")
    app("forecast-close", "caribouForecastClose")
    nodes.append({"id": "forecast-resume", "type": "dispatch", "data": {"keyword": "render", "config": {}}})
    redirect("e-render-image", "render-image", "forecast-check")
    active = "Boolean(state.caribouForecast?.until)"
    branch("forecast-show", active, "forecast-image", "render-image")
    edges.extend([
        link("forecast-decision", "forecast-check", "forecast-show"),
        dict(id="forecast-view", source="forecast-data", sourceHandle="fieldOutput",
             target="forecast-image", targetHandle="fieldInput/image", type="codeNodeEdge"),
        link("forecast-next", "weather-overlay-render", "forecast-boundary"),
        link("forecast-dismiss", "forecast-close", "forecast-resume"),
    ])
    # Dismiss the automatic card on a tap. Never route through the hidden
    # clock or weather hit boxes. A swipe is handled by the normal navCommand.
    for kind, edge in (("tap", "opi-tap-menu"), ("double", "weather-detail-double")):
        normal = "weather-detail-"+kind+"-if"
        redirect(edge, normal, "forecast-"+kind)
        branch("forecast-"+kind, active, "forecast-close", normal)

    if '"updateBounds"' in overlay and any(scene["id"] == UPDATES_SCENE for scene in scenes):
        for key, initial in (("updateDecision", "{}"), ("updateBounds", "null")):
            slide["fields"].append(dict(name=key, label=key, type="json", access="private",
                                        persist="memory", value=initial))
        nodes.append({"id": "updates-open", "type": "dispatch",
                      "data": {"keyword": "setCurrentScene", "config": {"sceneId": UPDATES_SCENE}}})
        hit = index["weather-detail-tap-hit"]["data"]["codeJS"].replace("state.weatherHitBounds", "state.updateBounds")
        for kind in ("tap", "double"):
            normal = "weather-detail-" + kind + "-if"
            redirect("forecast-" + kind + "-no", normal, "updates-" + kind)
            branch("updates-" + kind, hit, "updates-open", normal)

    # The existing overlay computes distinct clock and weather hit boxes,
    # even when both widgets share a single panel.
    if '"clockBounds"' in overlay and any(scene["id"] == CALENDAR_SCENE for scene in scenes):
        hit = index["weather-detail-double-hit"]["data"]["codeJS"].replace("state.weatherHitBounds", "state.clockBounds")
        tap = index["weather-detail-tap-hit"]["data"]
        tap["codeJS"] = "(" + tap["codeJS"] + ") || (" + hit + ")"
        nodes.append({"id": "clock-calendar", "type": "dispatch",
                      "data": {"keyword": "setCurrentScene", "config": {"sceneId": CALENDAR_SCENE}}})
        branch("clock-hit", hit, "clock-calendar")
        edges.append(link("clock-double", "weather-detail-double-if", "clock-hit", "field/elseNode"))


def add_weather_detail(scenes, overlay_source=None):
    slideshow = next(scene for scene in scenes if scene["id"] == SLIDESHOW)
    tap_link = next(edge for edge in slideshow["edges"] if edge["id"] == "opi-tap-menu")
    tap_link["target"] = "weather-detail-tap-if"
    hit = """(() => {
      const b=state.weatherHitBounds, x=Number(context.payload.x), y=Number(context.payload.y);
      return Boolean(b && x>=b.x && y>=b.y && x<b.x+b.width && y<b.y+b.height);
    })()"""
    slideshow["nodes"].extend([
        {"id": "weather-detail-double-tap", "type": "event", "data": {"keyword": "doubleTap"}},
        {"id": "weather-detail-go", "type": "dispatch",
         "data": {"keyword": "setCurrentScene", "config": {"sceneId": WEATHER_DETAIL}}},
    ])
    for kind in ("tap", "double"):
        node = "weather-detail-" + kind
        slideshow["nodes"].extend([
            {"id": node + "-hit", "type": "code", "data": {"code": "", "codeJS": hit,
                "codeArgs": [], "codeOutputs": [{"name": "condition", "type": "boolean"}]}},
            {"id": node + "-if", "type": "app", "data": {"keyword": "logic/ifElse", "config": {}}},
        ])
        slideshow["edges"].append(dict(id=node+"-condition", source=node+"-hit", sourceHandle="fieldOutput",
                                      target=node+"-if", targetHandle="fieldInput/condition", type="codeNodeEdge"))
    slideshow["edges"].extend([
        link("weather-detail-menu", "weather-detail-tap-if", "steve-control-open-menu", "field/elseNode"),
        link("weather-detail-double", "weather-detail-double-tap", "weather-detail-double-if"),
        link("weather-detail-open", "weather-detail-double-if", "weather-detail-go", "field/thenNode"),
    ])
    source = WEATHER_DETAIL_VIEW
    if overlay_source is not None:
        icons = "function cloud" + overlay_source.split("function cloud", 1)[1].split("function analogFace", 1)[0]
        source = icons + source
    detail = local_scene(WEATHER_DETAIL, "Weather Details", source, tap="export function run() {}")
    next(node for node in detail["nodes"] if node["id"] == "back")["data"]["config"]["sceneId"] = SLIDESHOW
    scenes.append(detail)
    if overlay_source is not None:
        add_hourly_weather(scenes, overlay_source)


def add_startup_preview(scene):
    # FrameOS does not support raster images inside its SVG renderer. Decode
    # the thumbnail first so the opaque Settings controls also cover any error
    # graphic that FrameOS paints while attempting a decode.
    keyword = "steveStartupPreview"
    config = {"name": keyword, "category": "data", "version": "1.0.0", "fields": [],
              "output": [{"name": "image", "type": "image"}]}
    source = STARTUP_PREVIEW_CHECK + """export function get(app) {
  const data=app.state.steveLocalResponse || app.state.steveLocalView;
  if(!startupPreviewAvailable(data)) return frameos.image({width:1,height:1});
  return frameos.image({base64:data.previewBase64});
}
"""
    scene["apps"][keyword] = {**config, "sources": {"config.json": json.dumps(config), "app.js": source}}
    scene["nodes"].extend([
        {"id": "startup-preview-if", "type": "app", "data": {"keyword": "logic/ifElse", "config": {}}},
        {"id": "startup-preview-ready", "type": "code", "data": {
            "code": "", "codeJS": "(() => {" + STARTUP_PREVIEW_CHECK +
            "return startupPreviewAvailable(state.steveLocalResponse || state.steveLocalView);})()", "codeArgs": [],
            "codeOutputs": [{"name": "condition", "type": "boolean"}],
        }},
        {"id": "startup-preview-source", "type": "app", "data": {"keyword": keyword, "config": {}}},
        {"id": "startup-preview-image", "type": "app", "data": {"keyword": "render/image", "config": {
            "placement": "top-left", "offsetX": "32", "offsetY": "255",
        }}},
    ])
    scene["edges"] = [edge for edge in scene["edges"] if edge["id"] != "render-view"]
    scene["edges"].extend([
        link("startup-preview-before-settings", "render", "startup-preview-if"),
        dict(id="startup-preview-when-ready", source="startup-preview-ready", sourceHandle="fieldOutput",
             target="startup-preview-if", targetHandle="fieldInput/condition", type="codeNodeEdge"),
        link("startup-preview-draw", "startup-preview-if", "startup-preview-image", "field/thenNode"),
        link("startup-preview-skip", "startup-preview-if", "image", "field/elseNode"),
        link("startup-preview-controls", "startup-preview-image", "image"),
        dict(id="startup-preview-data", source="startup-preview-source", sourceHandle="fieldOutput",
             target="startup-preview-image", targetHandle="fieldInput/image", type="codeNodeEdge"),
    ])


def add_panel_image(scene, section, prefix, offset, previous_edge):
    keyword = prefix.replace("-", "_")
    config = {"name": keyword, "category": "data", "version": "1.0.0", "fields": [],
              "output": [{"name": "image", "type": "image"}]}
    image_type = "jpeg" if section == "photos" else "png"
    magic = r"\/9j\/" if image_type == "jpeg" else "iVBORw0KGgo"
    source = REQUEST + r"""export function get() {
  const result=request("settings-media", "", 4000);
  const uri=result?.data, prefix="data:image/TYPE;base64,";
  if(typeof uri !== "string" || uri.length>60000 || !uri.startsWith(prefix))
    return frameos.image({width:1,height:1});
  const base64=uri.slice(prefix.length);
  if(base64.length%4!==0 || !/^MAGIC[A-Za-z0-9+/]*={0,2}$/.test(base64))
    return frameos.image({width:1,height:1});
  return frameos.image({base64});
}
""".replace("TYPE", image_type).replace("MAGIC", magic)
    scene["apps"][keyword] = {**config, "sources": {"config.json": json.dumps(config), "app.js": source}}
    condition, ready, data, image = (prefix + suffix for suffix in ("-if", "-ready", "-source", "-image"))
    step = json.dumps(section)
    scene["nodes"].extend([
        {"id": condition, "type": "app", "data": {"keyword": "logic/ifElse", "config": {}}},
        {"id": ready, "type": "code", "data": {
            "code": "", "codeJS": "(() => {const v=state.steveLocalResponse || state.steveLocalView;"
                                 f"return v?.step==={step} && v.hasPanelImage===true;}})()",
            "codeArgs": [], "codeOutputs": [{"name": "condition", "type": "boolean"}],
        }},
        {"id": data, "type": "app", "data": {"keyword": keyword, "config": {}}},
        {"id": image, "type": "app", "data": {"keyword": "render/image", "config": {
            "placement": "top-left", "offsetX": str(offset[0]), "offsetY": str(offset[1]),
        }}},
    ])
    next(edge for edge in scene["edges"] if edge["id"] == previous_edge)["target"] = condition
    scene["edges"].extend([
        dict(id=prefix + "-when-ready", source=ready, sourceHandle="fieldOutput",
             target=condition, targetHandle="fieldInput/condition", type="codeNodeEdge"),
        link(prefix + "-draw", condition, image, "field/thenNode"),
        link(prefix + "-skip", condition, "image", "field/elseNode"),
        link(prefix + "-controls", image, "image"),
        dict(id=prefix + "-data", source=data, sourceHandle="fieldOutput",
             target=image, targetHandle="fieldInput/image", type="codeNodeEdge"),
    ])


def add_settings(scenes, *, startup_screen=False, native_controls=False, csmp_tile=False):
    menu = next(scene for scene in scenes if scene["id"] == MENU)
    kinds = ("bg", "text", "hit", "if", "go")
    settings_ids = {f"menu-{tile}-{kind}" for tile in ("settings", "csmp") for kind in kinds}
    refresh = next(edge for edge in menu["edges"] if edge["id"] == "opi-menu-refresh")
    if refresh["source"] in {"menu-settings-if", "menu-csmp-if"}:
        branch = next(edge for edge in menu["edges"] if edge["id"] == "settings-branch")
        refresh["source"] = branch["source"]
    menu["nodes"] = [node for node in menu["nodes"] if node["id"] not in settings_ids]
    menu["edges"] = [edge for edge in menu["edges"]
                     if edge["source"] not in settings_ids and edge["target"] not in settings_ids]
    nodes = {node["id"]: node for node in menu["nodes"]}
    for kind in kinds:
        node = copy.deepcopy(nodes[f"menu-status-{kind}"])
        node["id"] = f"menu-settings-{kind}"
        menu["nodes"].append(node)
        nodes[node["id"]] = node
    nodes["menu-settings-bg"]["data"]["config"].update(startColor="#466360", endColor="#253d44")
    nodes["menu-status-text"]["data"]["config"]["text"] = "^(42)Status\n^(23)Network & storage"
    nodes["menu-settings-text"]["data"]["config"]["text"] = "^(42)Settings\n^(23)Wi-Fi, time & system"
    nodes["menu-settings-go"]["data"]["config"]["sceneId"] = SETTINGS_SCENE
    previous = refresh["source"]
    refresh["source"] = "menu-settings-if"
    menu["edges"].extend([
        link("settings-tile", "menu-grid", "menu-settings-bg", "field/render_functions[1][4]"),
        link("settings-label", "menu-settings-bg", "menu-settings-text"),
        link("settings-branch", previous, "menu-settings-if", "field/elseNode"),
        dict(id="settings-condition", source="menu-settings-hit", sourceHandle="fieldOutput",
             target="menu-settings-if", targetHandle="fieldInput/condition", type="codeNodeEdge"),
        link("settings-dispatch", "menu-settings-if", "menu-settings-go", "field/thenNode"),
    ])
    if csmp_tile:
        for kind in kinds:
            node = copy.deepcopy(nodes[f"menu-settings-{kind}"])
            node["id"] = f"menu-csmp-{kind}"
            menu["nodes"].append(node)
            nodes[node["id"]] = node
        nodes["menu-csmp-bg"]["data"]["config"].update(startColor="#405b80", endColor="#26384f")
        nodes["menu-csmp-text"]["data"]["config"]["text"] = "^(42)CSMP\n^(23)Photos & display"
        nodes["menu-csmp-go"]["data"]["config"]["sceneId"] = CSMP_SCENE
        refresh["source"] = "menu-csmp-if"
        menu["edges"].extend([
            link("csmp-tile", "menu-grid", "menu-csmp-bg"),
            link("csmp-label", "menu-csmp-bg", "menu-csmp-text"),
            link("csmp-branch", "menu-settings-if", "menu-csmp-if", "field/elseNode"),
            dict(id="csmp-condition", source="menu-csmp-hit", sourceHandle="fieldOutput",
                 target="menu-csmp-if", targetHandle="fieldInput/condition", type="codeNodeEdge"),
            link("csmp-dispatch", "menu-csmp-if", "menu-csmp-go", "field/thenNode"),
        ])
    configure_main_menu_tiles(menu)
    settings = local_scene(SETTINGS_SCENE, "SteveOS Settings", SETTINGS_VIEW,
                           tap=SETTINGS_TAP, open_action=SETTINGS_OPEN,
                           keyboard=SETTINGS_KEY)
    accept = next(node["data"] for node in settings["nodes"] if node["id"] == "accept-key")
    accept["codeJS"] = SETTINGS_KEY_GATE
    if startup_screen:
        add_startup_preview(settings)
    wifi = wifi_scene(SETTINGS_WIFI, "Settings Wi-Fi", SETTINGS_SCENE)
    replaced = {SETTINGS_SCENE, SETTINGS_WIFI, CSMP_SCENE, CALENDAR_SCENE, ACCESS_SCENE, UPDATES_SCENE}
    views = [settings, wifi]
    if native_controls:
        previous = "startup-preview-skip" if startup_screen else "render-view"
        add_panel_image(settings, "photos", "photo-panel-preview", (656, 279), previous)
        add_panel_image(settings, "remote", "remote-panel-preview", (850, 254), "photo-panel-preview-skip")
        status_open = SETTINGS_OPEN.replace('"settings-open"', '"settings-open-status"')
        views.append(local_scene(STATUS, "Caribou Device Status", SETTINGS_VIEW,
                                 tap=SETTINGS_TAP, open_action=status_open))
        replaced.add(STATUS)
    if csmp_tile:
        csmp = copy.deepcopy(settings)
        csmp.update(id=CSMP_SCENE, name="Caribou Settings Management Panel")
        csmp["apps"]["steveLocalOpen"]["sources"]["app.js"] = (
            SETTINGS_OPEN.replace('"settings-open"', '"settings-open-csmp"'))
        views.append(csmp)
        calendar = local_scene(
            CALENDAR_SCENE, "Calendar", SETTINGS_VIEW.replace('"Back to Menu"', '"Close"'),
            tap=SETTINGS_TAP,
            keyboard=SETUP_KEY.replace('"setup-key"', '"settings-calendar-key"'),
            open_action=SETTINGS_OPEN.replace('"settings-open"', '"settings-open-calendar"'),
        )
        next(node for node in calendar["nodes"] if node["id"] == "back")["data"]["config"]["sceneId"] = SLIDESHOW
        views.append(calendar)
        updates = local_scene(
            UPDATES_SCENE, "Security & Updates", UPDATES_VIEW,
            tap=SETTINGS_TAP.replace('"settings-tap"', '"settings-updates-tap"'),
            keyboard=SETUP_KEY.replace('"setup-key"', '"settings-updates-key"'),
            open_action=SETTINGS_OPEN.replace('"settings-open"', '"settings-open-updates"'),
        )
        next(node for node in updates["nodes"] if node["id"] == "back")["data"]["config"]["sceneId"] = SLIDESHOW
        views.append(updates)
        views.append(local_scene(
            ACCESS_SCENE, "Access Mode", SETTINGS_VIEW,
            tap=SETTINGS_TAP, keyboard=SETUP_KEY.replace('"setup-key"', '"settings-access-key"'),
            open_action=SETTINGS_OPEN.replace('"settings-open"', '"settings-open-access"'),
        ))
    scenes[:] = [scene for scene in scenes if scene["id"] not in replaced]
    scenes.extend(views)


# Keep both rows flush with the same margins, with the extra pixel in
# the centre of the three-tile row. Use these exact widths as split ratios
# so FrameOS, the press highlight and the tap handler agree at the edges.
MENU_MARGIN, MENU_GAP = 32, 24
MENU_ROW_HEIGHT = (800 - 2 * MENU_MARGIN - MENU_GAP) // 2
MENU_WIDTHS = {3: (389, 390, 389), 4: (286, 286, 286, 286)}


def menu_rows(nodes):
    top = ("resume", "status", "power")
    if "menu-csmp-bg" in nodes:
        top += ("csmp",)
    return (("menu-grid", top), ("menu-bottom", ("settings", "shutdown", "pair")))


def menu_tile_bounds(nodes):
    for row, (grid, keys) in enumerate(menu_rows(nodes)):
        left = MENU_MARGIN
        top = MENU_MARGIN + row * (MENU_ROW_HEIGHT + MENU_GAP)
        for column, (key, width) in enumerate(zip(keys, MENU_WIDTHS[len(keys)]), 1):
            yield grid, column, key, left, top, width, MENU_ROW_HEIGHT
            left += width + MENU_GAP


def configure_main_menu_tiles(menu):
    """Keep Wi-Fi in Settings and align the home tiles and their hit areas."""
    obsolete = {node["id"] for node in menu["nodes"] if node["id"].startswith("menu-wifi-")}
    if obsolete:
        incoming = next(edge for edge in menu["edges"] if edge["id"] == "opi-wifi-branch")
        outgoing = next(edge for edge in menu["edges"] if edge["id"] == "opi-shutdown-branch")
        incoming.update(id=outgoing["id"], target=outgoing["target"])
        menu["nodes"] = [node for node in menu["nodes"] if node["id"] not in obsolete]
        menu["edges"] = [edge for edge in menu["edges"]
                         if edge["source"] not in obsolete and edge["target"] not in obsolete]
    nodes = {node["id"]: node for node in menu["nodes"]}
    # Rebuild the two child splits even when upgrading an existing menu.
    menu["nodes"] = [node for node in menu["nodes"] if node["id"] not in {"menu-rows", "menu-bottom"}]
    menu["edges"] = [edge for edge in menu["edges"] if edge["id"] not in {"menu-row-1", "menu-row-2"}]
    edges = {edge["id"]: edge for edge in menu["edges"]}
    edges["opi-menu-layout"]["target"] = "menu-rows"
    edges["opi-menu-sleep"]["source"] = "menu-rows"
    outer = dict(rows="2", columns="1", margin=str(MENU_MARGIN), gap=str(MENU_GAP),
                 width_ratios="1", height_ratios="1 1", hideEmpty=False)
    menu["nodes"].append({"id": "menu-rows", "type": "app",
                          "data": {"keyword": "render/split", "config": outer}})
    bottom = {"id": "menu-bottom", "type": "app", "data": {"keyword": "render/split"}}
    menu["nodes"].append(bottom)
    nodes["menu-bottom"] = bottom
    for row, (grid, keys) in enumerate(menu_rows(nodes), 1):
        widths = MENU_WIDTHS[len(keys)]
        nodes[grid]["data"]["config"] = dict(
            rows="1", columns=str(len(keys)), margin="0", gap=str(MENU_GAP),
            width_ratios=" ".join(map(str, widths)), height_ratios="1", hideEmpty=False)
        menu["edges"].append(link(f"menu-row-{row}", "menu-rows", grid, f"field/render_functions[{row}][1]"))
    for grid, column, key, left, top, width, height in menu_tile_bounds(nodes):
        nodes[f"menu-{key}-hit"]["data"]["codeJS"] = (
            f"Number(context.payload.x)>={left} && Number(context.payload.x)<{left+width} "
            f"&& Number(context.payload.y)>={top} && Number(context.payload.y)<{top+height}")
        tile = next(edge for edge in menu["edges"]
                    if edge["source"] in {"menu-grid", "menu-bottom"} and edge["target"] == f"menu-{key}-bg")
        tile.update(source=grid, sourceHandle=f"field/render_functions[1][{column}]")


def add_idle_return(scene):
    """Use a native dispatch for idle return, just like the home menu.

    Start from user input and open events only. Render timers for feedback,
    media and jobs never reset the clock. The server marks steps that need
    time for entry, review, or completion and the same flag drives the header.
    """
    if any(node["id"] == "idle-if" for node in scene["nodes"]):
        return
    nodes, edges = scene["nodes"], scene["edges"]
    events = {node["data"]["keyword"]: node["id"] for node in nodes if node["type"] == "event"}
    if "open" not in events:
        nodes.append({"id": "open", "type": "event", "data": {"keyword": "open"}})
        edges.append(link("idle-initial-render", "open", "refresh"))
        events["open"] = "open"

    def field(name, code, target, key, type_name):
        nodes.append({"id": name, "type": "code", "data": {
            "code": "", "codeJS": code, "codeArgs": [],
            "codeOutputs": [{"name": key, "type": type_name}]}})
        edges.append(dict(id=name+"-field", source=name, sourceHandle="fieldOutput", target=target,
                          targetHandle="fieldInput/"+key, type="codeNodeEdge"))

    for event in ("open", "tap", "pointerDown", "keyDown", "textInput"):
        if event not in events:
            continue
        stamp = "idle-"+event
        outgoing, = [edge for edge in edges if edge["source"] == events[event]]
        outgoing["source"] = stamp
        nodes.append({"id": stamp, "type": "app", "data": {
            "keyword": "logic/setAsState", "config": {"stateKey": "caribouActiveAt"}}})
        edges.append(link(stamp+"-record", events[event], stamp))
        field(stamp+"-now", "Date.now()", stamp, "valueJson", "json")

    render, = [edge for edge in edges if edge["source"] == events["render"]]
    render.update(source="idle-if", sourceHandle="field/elseNode")
    nodes.extend([
        {"id": "idle-if", "type": "app", "data": {"keyword": "logic/ifElse", "config": {}}},
        {"id": "idle-home", "type": "dispatch", "data": {
            "keyword": "setCurrentScene", "config": {"sceneId": SLIDESHOW}}},
    ])
    edges.extend([link("idle-check", events["render"], "idle-if"),
                  link("idle-expired", "idle-if", "idle-home", "field/thenNode")])
    field("idle-elapsed", "Number(state.caribouActiveAt)>0 && "
          f"Date.now()-Number(state.caribouActiveAt)>={MENU_IDLE_SECONDS * 1000} && "
          "!(state.steveLocalResponse || state.steveLocalView || {}).stayOpen",
          "idle-if", "condition", "boolean")


def add_main_menu_feedback(scenes):
    """Highlight the native tiles on contact without dispatching their actions."""
    menu = next(scene for scene in scenes if scene["id"] == MENU)
    prefix = "menu-press-"
    menu["nodes"] = [node for node in menu["nodes"] if not node["id"].startswith(prefix)]
    menu["edges"] = [edge for edge in menu["edges"] if not edge["id"].startswith(prefix)]
    nodes = {node["id"]: node for node in menu["nodes"]}

    def field(name, expression, datatype, target, input_name):
        node_id = prefix + name
        menu["nodes"].append({"id": node_id, "type": "code", "data": {
            "code": "", "codeJS": expression, "codeArgs": [],
            "codeOutputs": [{"name": input_name, "type": datatype}]}})
        menu["edges"].append({"id": node_id, "source": node_id, "target": target,
                              "sourceHandle": "fieldOutput", "targetHandle": "fieldInput/" + input_name,
                              "type": "codeNodeEdge"})

    for event in ("pointerDown", "pointerCancel"):
        event_id = prefix + event
        menu["nodes"].append({"id": event_id, "type": "event", "data": {"keyword": event}})
        menu["edges"].append(link(event_id, event_id, prefix + "state"))
    menu["nodes"].extend([
        {"id": prefix + "state", "type": "app", "data": {
            "keyword": "logic/setAsState", "config": {"stateKey": "stevePress"}}},
        {"id": prefix + "render", "type": "dispatch", "data": {"keyword": "render", "config": {}}},
    ])
    menu["edges"].append(link(prefix + "render", prefix + "state", prefix + "render"))
    field("record", """(() => {
        const x = Number(context.payload.x), y = Number(context.payload.y);
        return context.event === "pointerDown" && context.payload.button === 0 &&
            Number.isFinite(x) && Number.isFinite(y) ? [x, y, Date.now() + 250] : [];
    })()""", "json", prefix + "state", "valueJson")

    active = "Array.isArray(state.stevePress) && Date.now() < state.stevePress[2]"
    for _, _, name, left, top, width, height in menu_tile_bounds(nodes):
        hit = (f"{active} && state.stevePress[0] >= {left} && state.stevePress[0] < {left + width}"
               f" && state.stevePress[1] >= {top} && state.stevePress[1] < {top + height}")
        tile = f"menu-{name}-bg"
        config = nodes[tile]["data"]["config"]
        for color, selected in (("startColor", "#648cbd"), ("endColor", "#385a80")):
            field(f"{name}-{color}", f"{hit} ? {json.dumps(selected)} : {json.dumps(config[color])}",
                  "color", tile, color)

    nodes["menu-sleep"]["data"]["config"]["duration"] = str(MENU_IDLE_SECONDS)
    nodes["menu-timeout-code"]["data"]["codeJS"] = (
        f"!({active}) && Number(state.openedAt)>0 && now()-Number(state.openedAt)>={MENU_IDLE_SECONDS}")
    remaining = f"Math.max(0.05, Math.min({MENU_IDLE_SECONDS}, {MENU_IDLE_SECONDS} + Number(state.openedAt || now()) - now()))"
    field("duration", f"{active} ? Math.max(0.01, (state.stevePress[2] - Date.now()) / 1000) : {remaining}",
          "float", "menu-sleep", "duration")
    timed = {SHUTDOWN, STATUS, SETTINGS_SCENE, CSMP_SCENE, *(item[0] for item in POWER_CONFIRM.values())}
    for scene in scenes:
        if scene["id"] in timed:
            add_idle_return(scene)


def build(runtime, shared_menu):
    scenes = json.loads((runtime / "scenes.json").read_text())
    if len(scenes) != 1 or scenes[0]["id"] != SLIDESHOW:
        raise ValueError("Unexpected Orange Pi slideshow package")
    slideshow = scenes[0]
    replace = {"e-tap-weather-if", "e-weather-cond", "e-weather-then", "e-weather-else"}
    if not replace <= {edge["id"] for edge in slideshow["edges"]}:
        raise ValueError("Unrecognized shared slideshow tap routing")
    slideshow["edges"] = [edge for edge in slideshow["edges"] if edge["id"] not in replace]
    slideshow["edges"].append(link("opi-tap-menu", "steve-control-tap", "steve-control-open-menu"))

    menu = json.loads(shared_menu.read_text(encoding="utf-8-sig"))
    if menu["id"] != MENU:
        raise ValueError("Unexpected Mk I menu scene")
    keep = {
        "menu-open", "menu-open-now", "menu-open-set", "menu-open-render", "menu-render",
        "menu-timeout-code", "menu-timeout-if", "menu-timeout-home", "menu-grid", "menu-sleep",
        "menu-resume-bg", "menu-resume-text", "menu-status-bg", "menu-status-text",
        "menu-tap", "menu-tap-now", "menu-tap-set", "menu-resume-hit", "menu-resume-if",
        "menu-resume-go", "menu-status-hit", "menu-status-if", "menu-status-go", "menu-tap-refresh",
    }
    nodes = {node["id"]: node for node in menu["nodes"] if node["id"] in keep}
    if set(nodes) != keep:
        raise ValueError("Shared menu graph changed")
    menu["nodes"] = list(nodes.values())
    menu["edges"] = [e for e in menu["edges"] if e["source"] in keep and e["target"] in keep]
    menu.pop("apps", None)
    menu["name"] = "SteveOS Touch Menu"
    nodes["menu-grid"]["data"]["config"].update(rows="2", columns="3", margin="32", height_ratios="1 1", width_ratios="1 1 1")
    for name, minimum, maximum in (("resume", 32, 421), ("status", 445, 834)):
        nodes[f"menu-{name}-hit"]["data"]["codeJS"] = (
            "(() => { const x=Number(context.payload.x), y=Number(context.payload.y); "
            f"return x >= {minimum} && x < {maximum} && y >= 32 && y < 388; }})()"
        )
    nodes["menu-status-text"]["data"]["config"]["text"] = "^(42)STATUS\n^(23)Device information"
    for kind in ("bg", "text", "hit", "if"):
        node = copy.deepcopy(nodes[f"menu-status-{kind}"])
        node["id"] = f"menu-power-{kind}"
        menu["nodes"].append(node)
        nodes[node["id"]] = node
    nodes["menu-power-bg"]["data"]["config"].update(startColor="#6b4f8a", endColor="#39284d")
    nodes["menu-power-text"]["data"]["config"]["text"] = "^(42)SCREEN OFF\n^(23)Tap the screen to wake"
    nodes["menu-power-hit"]["data"]["codeJS"] = (
        "(() => { const x=Number(context.payload.x), y=Number(context.payload.y); "
        "return x >= 858 && x < 1248 && y >= 32 && y < 388; })()"
    )
    menu["nodes"].append({"id": "opi-power-action", "type": "app", "data": {"keyword": "steveMenuPower", "config": {}}})
    app_config = {"name": "SteveOS Screen Off", "category": "logic", "version": "1.0.0", "fields": [], "output": []}
    app_js = """export function run(app, context) {
  try {
    frameos.httpRequest("http://127.0.0.1:8788/screen-off", {
      method: "POST", headers: {"X-SteveOS-Action": "screen-off"}, timeoutMs: 7000
    })
  } catch (error) {
    frameos.log("SteveOS Screen Off request failed", String(error))
  }
  return null
}
"""
    menu["apps"] = {"steveMenuPower": {**app_config, "sources": {"config.json": json.dumps(app_config), "app.js": app_js}}}
    # Replace Mk I grid positions for the three local actions.
    menu["edges"] = [e for e in menu["edges"] if e["source"] != "menu-grid"
                     and e["targetHandle"] != "fieldInput/inputImage"]
    menu["edges"].extend([
        link("opi-menu-layout", "menu-timeout-if", "menu-grid", "field/elseNode"),
        link("opi-resume-tile", "menu-grid", "menu-resume-bg", "field/render_functions[1][1]"),
        link("opi-status-tile", "menu-grid", "menu-status-bg", "field/render_functions[1][2]"),
        link("opi-menu-sleep", "menu-grid", "menu-sleep"),
        link("opi-menu-tap", "menu-tap-set", "menu-resume-if"),
        link("opi-status-branch", "menu-resume-if", "menu-status-if", "field/elseNode"),
        link("opi-power-branch", "menu-status-if", "menu-power-if", "field/elseNode"),
        link("opi-power-tile", "menu-grid", "menu-power-bg", "field/render_functions[1][3]"),
        link("opi-power-label", "menu-power-bg", "menu-power-text"),
        dict(id="opi-power-condition", source="menu-power-hit", sourceHandle="fieldOutput",
             target="menu-power-if", targetHandle="fieldInput/condition", type="codeNodeEdge"),
        link("opi-power-dispatch", "menu-power-if", "opi-power-action", "field/thenNode"),
        link("opi-menu-refresh", "menu-power-if", "menu-tap-refresh", "field/elseNode"),
    ])
    for index, name, label, description, scene_id in (
        (1, "wifi", "Wi-Fi", "Choose a network", WIFI),
        (2, "shutdown", "POWER", "Shut down or reboot", SHUTDOWN),
    ):
        for kind in ("bg", "text", "hit", "if", "go"):
            node = copy.deepcopy(nodes[f"menu-status-{kind}"])
            node["id"] = f"menu-{name}-{kind}"
            menu["nodes"].append(node)
            nodes[node["id"]] = node
        prefix = f"menu-{name}"
        left = 32 + (index - 1) * 413
        nodes[prefix + "-bg"]["data"]["config"].update(
            startColor="#1d666e" if name == "wifi" else "#823d4b",
            endColor="#153841" if name == "wifi" else "#492531")
        nodes[prefix + "-text"]["data"]["config"]["text"] = f"^(42){label}\n^(23){description}"
        nodes[prefix + "-hit"]["data"]["codeJS"] = (
            "(() => { const x=Number(context.payload.x),y=Number(context.payload.y); "
            f"return x>={left} && x<{left + 389} && y>=412 && y<768; }})()")
        nodes[prefix + "-go"]["data"]["config"]["sceneId"] = scene_id
        menu["edges"].extend([
            link(prefix + "-tile", "menu-grid", prefix + "-bg", f"field/render_functions[2][{index}]"),
            link(prefix + "-label", prefix + "-bg", prefix + "-text"),
            dict(id=prefix + "-condition", source=prefix + "-hit", sourceHandle="fieldOutput",
                 target=prefix + "-if", targetHandle="fieldInput/condition", type="codeNodeEdge"),
            link(prefix + "-dispatch", prefix + "-if", prefix + "-go", "field/thenNode"),
        ])
    menu["edges"] = [edge for edge in menu["edges"] if edge["id"] != "opi-menu-refresh"]
    menu["edges"].extend([
        link("opi-wifi-branch", "menu-power-if", "menu-wifi-if", "field/elseNode"),
        link("opi-shutdown-branch", "menu-wifi-if", "menu-shutdown-if", "field/elseNode"),
        link("opi-menu-refresh", "menu-shutdown-if", "menu-tap-refresh", "field/elseNode"),
    ])
    status = local_scene(STATUS, "SteveOS Device Status", STATUS_VIEW)
    wifi = wifi_scene(WIFI, "SteveOS Wi-Fi")
    shutdown = local_scene(SHUTDOWN, "SteveOS Power", POWER_VIEW)
    scenes = [slideshow, menu, status, wifi, shutdown]
    add_pairing(scenes)
    add_power_options(scenes)
    polish(scenes)
    add_wizard(scenes)
    add_settings(scenes)
    add_main_menu_feedback(scenes)
    (runtime / "scenes.json").write_text(json.dumps(scenes) + "\n")



if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
