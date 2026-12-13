#!/usr/bin/env python3
import argparse
import copy
import json
from pathlib import Path

SLIDESHOW_ID = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
MENU_ID = "4607bd7e-9825-5284-be7d-5e51f4815345"
QR_ID = "51505150-5150-4515-8515-515051505150"
SYSTEM_ID = "51505150-5150-4515-8515-53595354454d"
INTERVAL_ID = "51505150-5150-4515-8515-494e5452564c"
SCHEDULE_ID = "51505150-5150-4515-8515-534348454455"

parser = argparse.ArgumentParser(
    description="Build the Steve touchscreen-control scene bundle without changing production."
)
parser.add_argument("--slideshow", default="scenes/steve-local-fade.json")
parser.add_argument("--menu", default="scenes/steve-5150-control-menu.json")
parser.add_argument("--qr", default="scenes/steve-5150-upload-qr.json")
parser.add_argument("--system", default="scenes/steve-5150-system.json")
parser.add_argument("--interval", default="scenes/steve-5150-interval.json")
parser.add_argument("--schedule", default="scenes/steve-5150-display-schedule.json")
parser.add_argument("output")
args = parser.parse_args()

def load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)

slideshow_doc = load_json(args.slideshow)
if not isinstance(slideshow_doc, list) or len(slideshow_doc) != 1:
    raise SystemExit("Expected slideshow source to contain exactly one scene.")

slideshow = copy.deepcopy(slideshow_doc[0])
menu = load_json(args.menu)
qr = load_json(args.qr)
system_scene = load_json(args.system)
interval_scene = load_json(args.interval)
schedule_scene = load_json(args.schedule)

if slideshow.get("id") != SLIDESHOW_ID:
    raise SystemExit(f"Unexpected slideshow id: {slideshow.get('id')}")
if menu.get("id") != MENU_ID:
    raise SystemExit(f"Unexpected menu id: {menu.get('id')}")
if qr.get("id") != QR_ID:
    raise SystemExit(f"Unexpected QR id: {qr.get('id')}")
for scene, expected, label in (
    (system_scene, SYSTEM_ID, "system"),
    (interval_scene, INTERVAL_ID, "interval"),
    (schedule_scene, SCHEDULE_ID, "schedule"),
):
    if scene.get("id") != expected:
        raise SystemExit(f"Unexpected {label} scene id: {scene.get('id')}")

existing_ids = {node.get("id") for node in slideshow.get("nodes", [])}
for required_free in ("steve-control-tap", "steve-control-open-menu"):
    if required_free in existing_ids:
        raise SystemExit(f"Slideshow already contains generated node id {required_free}")

tap_listeners = [
    node for node in slideshow.get("nodes", [])
    if node.get("type") == "event" and node.get("data", {}).get("keyword") == "tap"
]
if tap_listeners:
    raise SystemExit("Base slideshow already has a tap listener; refuse to add a second interaction path.")

slideshow.setdefault("nodes", []).extend([
    {
        "id": "steve-control-tap",
        "type": "event",
        "position": {"x": -500, "y": 360},
        "data": {"keyword": "tap"},
        "width": 220,
        "height": 100,
    },
    {
        "id": "steve-control-open-menu",
        "type": "dispatch",
        "position": {"x": -160, "y": 360},
        "data": {
            "keyword": "setCurrentScene",
            "config": {"sceneId": MENU_ID},
        },
        "width": 320,
        "height": 100,
    },
])
slideshow.setdefault("edges", []).append(
    {
        "id": "steve-control-edge-tap-menu",
        "source": "steve-control-tap",
        "sourceHandle": "next",
        "target": "steve-control-open-menu",
        "targetHandle": "prev",
        "type": "appNodeEdge",
    }
)

bundle = [slideshow, menu, qr, system_scene, interval_scene, schedule_scene]
ids = [scene.get("id") for scene in bundle]
if len(ids) != len(set(ids)):
    raise SystemExit("Duplicate scene IDs in generated bundle.")

output = Path(args.output)
output.parent.mkdir(parents=True, exist_ok=True)
with output.open("w", encoding="utf-8") as handle:
    json.dump(bundle, handle, indent=2)
    handle.write("\n")

print(f"bundle={output}")
for scene in bundle:
    print(f"scene={scene['id']} name={scene.get('name')}")
print("tap_route=slideshow->control-menu")
print("menu_upload_route=control-menu->upload-qr")
print("menu_resume_route=control-menu->slideshow")
print("menu_system_route=control-menu->system")
print("system_routes=system->interval/display-schedule/main-menu")
print("qr_back_route=upload-qr->control-menu")
print("timeouts=menu:30s qr:75s")
