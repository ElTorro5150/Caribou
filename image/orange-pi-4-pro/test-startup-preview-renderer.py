"""Exercise the generated startup preview graph and Settings renderers."""

import json
from pathlib import Path
import runpy
import subprocess
import unittest


class StartupPreviewRendererTest(unittest.TestCase):
    def test_revealed_access_entry_never_goes_into_scene_state(self):
        menu = runpy.run_path(str(Path(__file__).with_name("build-touch-menu.py")))
        subprocess.run(["node", "--input-type=module", "-e", r"""
import assert from "node:assert/strict";
import fs from "node:fs";
const {get}=await import("data:text/javascript;base64,"+fs.readFileSync(0).toString("base64"));
const state={};
let entry="Q<9&>Z", calls=0;
globalThis.frameos={
  svg:raw=>raw,
  setState(k,v){state[k]=v;assert(!JSON.stringify(state).includes(entry));},
  httpRequest(url,opts){
    assert.equal(url,"http://127.0.0.1:8788/settings-access-view");
    assert.equal(opts.headers["X-SteveOS-Action"],"settings-access-view");
    ++calls;
    return {status:200,body:JSON.stringify({entry})};
  }
};
const draw=visible=>{
  state.steveLocalResponse={step:"access-mode",title:"Access Mode",stayOpen:true,
    accessVisible:visible,accessLength:entry.length,lines:[[52,343,"Create Password:",226]],buttons:[]};
  return get({state});
};
assert.match(draw(false),/[*]{6}/);
assert.equal(calls,0);
assert.match(draw(true),/Q&lt;9&amp;&gt;Z/);
assert.doesNotMatch(draw(false),/Q&lt;/);
assert.equal(calls,1);
entry="M".repeat(124)+"!end";
assert.match(draw(true),/…M+!end/);
assert(!JSON.stringify(state).includes("!end"));
"""], input=menu["SETTINGS_VIEW"].encode(), check=True)

    def test_preview_and_placeholder_keep_settings_controls_visible(self):
        menu = runpy.run_path(str(Path(__file__).with_name("build-touch-menu.py")))
        settings = menu["local_scene"](menu["SETTINGS_SCENE"], "Settings", menu["SETTINGS_VIEW"],
                                      tap=menu["SETTINGS_TAP"], open_action=menu["SETTINGS_OPEN"])
        menu["add_startup_preview"](settings)
        subprocess.run(["node", "--input-type=module", "-e", r"""
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const scene = JSON.parse(readFileSync(0, 'utf8'));
const readApp = name => import('data:text/javascript;base64,' +
  Buffer.from(scene.apps[name].sources['app.js']).toString('base64'));
const {get: controls} = await readApp('steveLocalView');
const {get: artwork} = await readApp('steveStartupPreview');
const ready = scene.nodes.find(node => node.id === 'startup-preview-ready').data.codeJS;
const layer = scene.nodes.find(node => node.id === 'startup-preview-image');
assert.deepEqual(layer.data.config, {placement:'top-left', offsetX:'32', offsetY:'255'});
const connects = (source, target, sourceHandle) => scene.edges.some(edge =>
  edge.source === source && edge.target === target && edge.sourceHandle === sourceHandle);
assert.ok(connects('render','startup-preview-if','next'));
assert.ok(connects('startup-preview-if','startup-preview-image','field/thenNode'));
assert.ok(connects('startup-preview-image','image','next'));
assert.ok(connects('startup-preview-if','image','field/elseNode'));

const screen = {
  step:'startup', previewTitle:'Fjord & moon <art>', previewGroup:'Regular screens',
  previewPage:'1 / 3', previewBase64:'/9j/2QAAAAAA/Q==', message:'Saved',
  buttons:[[720,677,288,64,'Back to Settings',false,false],[1024,677,224,64,'Save',false,false]],
};
const app = {state:{}};
const sleep = [];
let response = null;
globalThis.frameos = {
  setState:(key,value) => {app.state[key] = value;},
  setNextSleep:seconds => sleep.push(seconds),
  svg:svg => svg,
  image:spec => spec,
  httpRequest:() => response ? {status:200, body:JSON.stringify(response)} : {status:503},
};
function paint(data) {
  app.state.steveLocalResponse = data;
  const imageFirst = runInNewContext(ready, {state:app.state});
  const raster = imageFirst ? artwork(app) : null;
  return {raster, svg:controls(app)};
}
let result = paint(screen);
assert.deepEqual(result.raster, {base64:screen.previewBase64});
assert.match(result.svg, /x="732" y="255" width="548" height="394"/);
assert.match(result.svg, /fill="none" stroke="#344b67"/);
assert.match(result.svg, /Fjord &amp; moon &lt;art&gt;/);
assert.match(result.svg, /text-anchor="middle"[^>]*>1 \/ 3</);
assert.match(result.svg, /Back to Settings/);
assert.match(result.svg, /Saved/);
assert.doesNotMatch(result.svg, /Preview unavailable|<image/);

for (const previewBase64 of ['', 'not a jpeg', '/9j/' + 'A'.repeat(131072)]) {
  result = paint({...screen,previewBase64});
  assert.equal(result.raster, null);
  assert.match(result.svg, /Preview unavailable/);
  assert.match(result.svg, /Back to Settings/);
}

result = paint({step:'settings',title:'Device settings',description:'Choose a setting',buttons:[]});
assert.equal(result.raster, null);
assert.match(result.svg, /Device settings/);
assert.doesNotMatch(result.svg, /Preview unavailable/);

app.state = {};
response = screen;
result = paint(null);
assert.equal(result.raster, null);
assert.equal(sleep.at(-1), 0.1);
result = paint(null);
assert.deepEqual(result.raster, {base64:screen.previewBase64});
assert.doesNotMatch(result.svg, /Preview unavailable/);
"""], input=json.dumps(settings), text=True, check=True)

    def test_native_panel_images_use_the_media_request(self):
        menu = runpy.run_path(str(Path(__file__).with_name("build-touch-menu.py")))
        scene = menu["local_scene"](menu["SETTINGS_SCENE"], "Settings", menu["SETTINGS_VIEW"])
        menu["add_panel_image"](scene, "photos", "photo-panel-preview", (656, 279), "render-view")
        menu["add_panel_image"](scene, "remote", "remote-panel-preview", (850, 254), "photo-panel-preview-skip")
        subprocess.run(["node", "--input-type=module", "-e", r"""
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const scene = JSON.parse(readFileSync(0, 'utf8'));
const readApp = name => import('data:text/javascript;base64,' +
  Buffer.from(scene.apps[name].sources['app.js']).toString('base64'));
const entries = [
  ['photo_panel_preview','data:image/jpeg;base64,/9j/2Q==','/9j/2Q=='],
  ['remote_panel_preview','data:image/png;base64,iVBORw0KGgo=','iVBORw0KGgo='],
];
let data;
globalThis.frameos = {
  image: spec => spec,
  httpRequest: (url, options) => {
    assert.equal(url, 'http://127.0.0.1:8788/settings-media');
    assert.equal(options.headers['X-SteveOS-Action'], 'settings-media');
    return {status:200, body:JSON.stringify({data})};
  },
};
for (const [name, uri, base64] of entries) {
  const {get} = await readApp(name);
  data = uri;
  assert.deepEqual(get(), {base64});
  data = 'http://outside.invalid/preview.jpg';
  assert.deepEqual(get(), {width:1,height:1});
}
"""], input=json.dumps(scene), text=True, check=True)


if __name__ == "__main__":
    unittest.main()
