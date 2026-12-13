"""Evaluate actual scene JavaScript; fixed launch payload and nonoverlapping taps."""
import json,shutil,subprocess,unittest
from pathlib import Path

class MenuUploadShortcutTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'),'Node required to evaluate scene JavaScript')
    def test_render_grid_and_every_screen_pixel_route_to_the_correct_action(self):
        scene=json.loads((Path(__file__).parents[1]/'scenes/steve-5150-control-menu.json').read_text())
        script=r'''
const fs=require('fs'),assert=require('assert');const scene=JSON.parse(fs.readFileSync(0,'utf8'));
const nodes=Object.fromEntries(scene.nodes.map(n=>[n.id,n]));
const outer=nodes['menu-layout'].data.config,grid=nodes['menu-grid'].data.config,bottom=nodes['menu-backup-row'].data.config;
assert.equal(outer.rows,'2');assert.equal(outer.columns,'1');assert.equal(outer.height_ratios,'3 1');
assert.equal(outer.margin,'32');assert.equal(outer.gap,'24');assert.equal(grid.margin,'0');
assert.equal(grid.rows,'2');assert.equal(grid.columns,'2');assert.equal(grid.gap,'24');
assert.equal(bottom.rows,'1');assert.equal(bottom.columns,'2');assert.equal(bottom.gap,'24');
// Derive rectangles from the public split configuration and 1024x600 panel.
const m=+outer.margin,g=+outer.gap,w=1024-2*m,h=600-2*m;
const top=(h-g)*3/4,cellW=(w-(+grid.gap))/2,cellH=(top-(+grid.gap))/2;
const regions={upload:[m,m,cellW,cellH],resume:[m+cellW+g,m,cellW,cellH],status:[m,m+cellH+g,cellW,cellH],
 system:[m+cellW+g,m+cellH+g,cellW,cellH],direct:[m,m+top+g,cellW,h-top-g],
 backup:[m+cellW+g,m+top+g,cellW,h-top-g]};
const hit=Object.fromEntries(Object.keys(regions).map(k=>[k,new Function('context','return '+nodes['menu-'+k+'-hit'].data.codeJS)]));
for(let y=0;y<600;y++)for(let x=0;x<1024;x++){
 let total=0;for(const [k,r] of Object.entries(regions)){
  const expected=x>=r[0]&&x<r[0]+r[2]&&y>=r[1]&&y<r[1]+r[3];
  const actual=hit[k]({payload:{x,y}});assert.equal(actual,expected,`${k} at ${x},${y}`);total+=actual?1:0;
 }assert(total<=1,'Overlapping menu actions');
}
assert(nodes['menu-status-text'].data.config.text.includes('STATUS'));
assert(nodes['menu-direct-text'].data.config.text.includes('START UPLOAD WI-FI'));
let writes=[];const frameos={writeAsset:(...args)=>(writes.push(args),true),log:()=>{}};
const code=scene.apps.steveUploadWifiLaunch.sources['app.js'].replace('export function run','function run');
new Function('frameos',code+'; return run({},{});')(frameos);
assert.deepEqual(writes,[['.steve-control/wifi-request','dXBsb2FkCg==']]);
assert.equal(Buffer.from(writes[0][1],'base64').toString(),'upload\n');
assert(!code.includes('sudo'));assert(!code.includes('systemctl'));
assert(scene.edges.some(e=>e.source==='menu-direct-if'&&e.sourceHandle==='field/thenNode'&&e.target==='menu-direct-launch'));
console.log('PASS: all menu pixels, fixed local request, Status retained');
'''
        result=subprocess.run(['node','-e',script],input=json.dumps(scene),text=True,capture_output=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)

if __name__=='__main__':unittest.main()
