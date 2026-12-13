"""Exercise both menu layouts using the real shared scene and generated JS."""
import json
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
builder = runpy.run_path(str(ROOT / "image/orange-pi-4-pro/build-touch-menu.py"))


class HomeMenuTest(unittest.TestCase):
    def test_menu_and_repeated_upgrades(self):
        with TemporaryDirectory() as temp:
            scene_path = Path(temp) / "scenes.json"
            removed = ("e-tap-weather-if", "e-weather-cond", "e-weather-then", "e-weather-else")
            scene_path.write_text(json.dumps([dict(id=builder["SLIDESHOW"], edges=[dict(id=e) for e in removed])]))
            builder["build"](Path(temp), ROOT / "scenes/steve-5150-control-menu.json")
            scenes = json.loads(scene_path.read_bytes())
        for csmp in (False, True, True, False):
            builder["add_settings"](scenes, csmp_tile=csmp)
            builder["add_main_menu_feedback"](scenes)
            by_id = {scene["id"]: scene for scene in scenes}
            home = by_id[builder["MENU"]]
            nodes = {node["id"]: node for node in home["nodes"]}
            self.assertEqual(len(nodes), len(home["nodes"]))
            edges = {edge["id"]: edge for edge in home["edges"]}
            self.assertEqual(len(edges), len(home["edges"]))
            self.assertTrue(all(e["source"] in nodes and e["target"] in nodes for e in home["edges"]))
            self.assertEqual(edges["opi-menu-layout"]["target"], "menu-rows")
            self.assertEqual(edges["opi-menu-sleep"]["source"], "menu-rows")
            self.assertEqual(nodes["menu-pair-go"]["data"]["config"]["sceneId"], builder["PAIRING"])
            self.assertIn("Pair Device", nodes["menu-pair-text"]["data"]["config"]["text"])
            self.assertEqual(by_id[builder["PAIRING"]]["name"], "Pair Device")
            self.assertIn("phone or tablet", by_id[builder["PAIRING"]]["apps"]["steveLocalView"]["sources"]["app.js"])
            expected = {}
            for row, keys in enumerate([["resume", "status", "power"] + (["csmp"] if csmp else []),
                                        ["settings", "shutdown", "pair"]], 1):
                grid = edges[f"menu-row-{row}"]["target"]
                config = nodes[grid]["data"]["config"]
                self.assertEqual(config["columns"], str(len(keys)))
                self.assertEqual(config["margin"], "0")
                self.assertEqual(config["gap"], "24")
                widths = [int(w) for w in config["width_ratios"].split()]
                self.assertEqual(widths, [286]*4 if len(keys) == 4 else [389, 390, 389])
                x = 32
                for col, (key, width) in enumerate(zip(keys, widths), 1):
                    edges_here = [edge["target"] for edge in home["edges"] if edge["source"] == grid
                                  and edge["sourceHandle"] == f"field/render_functions[1][{col}]"]
                    self.assertEqual(edges_here, [f"menu-{key}-bg"])
                    expected[key] = [x, (32 if row == 1 else 412), width, 356]
                    x += width + 24
                self.assertEqual(x - 24, 1248)
            subprocess.run(["node", "--input-type=module", "-e", r"""
import assert from "node:assert/strict";
import fs from "node:fs";
const {nodes,expected}=JSON.parse(fs.readFileSync(0,"utf8"));
const expr=(id,arg)=>new Function(arg,"return "+nodes[id].data.codeJS);
const tiles=Object.entries(expected).map(([name,box])=>({
  box, hit:expr("menu-"+name+"-hit","context"),
  light:expr("menu-press-"+name+"-startColor","state")
}));
for(const [x,y,w,h] of Object.values(expected)){
  for(const px of [x-1,x,x+Math.floor(w/2),x+w-1,x+w])
    for(const py of [y-1,y,y+Math.floor(h/2),y+h-1,y+h]){
      for(const {box:[l,t,width,height],hit,light} of tiles){
        const inside=px>=l && px<l+width && py>=t && py<t+height;
        assert.equal(hit({payload:{x:px,y:py}}),inside);
        assert.equal(light({stevePress:[px,py,Date.now()+2000]})==="#648cbd",inside);
      }
    }
}
"""], input=json.dumps(dict(nodes=nodes, expected=expected)), text=True, check=True)


if __name__ == "__main__":
    unittest.main()
