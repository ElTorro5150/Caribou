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

TAP_NODE_ID = "steve-control-tap"
DISPATCH_NODE_ID = "steve-control-open-menu"
EDGE_ID = "steve-control-edge-tap-menu"

parser = argparse.ArgumentParser(
    description="Merge Steve touchscreen scenes into an existing FrameOS scenes.json while preserving unrelated scenes."
)
parser.add_argument("current_scenes")
parser.add_argument("output")
parser.add_argument("--menu", default="scenes/steve-5150-control-menu.json")
parser.add_argument("--qr", default="scenes/steve-5150-upload-qr.json")
parser.add_argument("--system", default="scenes/steve-5150-system.json")
parser.add_argument("--interval", default="scenes/steve-5150-interval.json")
parser.add_argument("--schedule", default="scenes/steve-5150-display-schedule.json")
args = parser.parse_args()

def load(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)

def tap_route_nodes():
    return [
        {
            "id": TAP_NODE_ID,
            "type": "event",
            "position": {"x": -500, "y": 360},
            "data": {"keyword": "tap"},
            "width": 220,
            "height": 100,
        },
        {
            "id": DISPATCH_NODE_ID,
            "type": "dispatch",
            "position": {"x": -160, "y": 360},
            "data": {
                "keyword": "setCurrentScene",
                "config": {"sceneId": MENU_ID},
            },
            "width": 320,
            "height": 100,
        },
    ]

def tap_route_edge():
    return {
        "id": EDGE_ID,
        "source": TAP_NODE_ID,
        "sourceHandle": "next",
        "target": DISPATCH_NODE_ID,
        "targetHandle": "prev",
        "type": "appNodeEdge",
    }

current = load(args.current_scenes)
menu = load(args.menu)
qr = load(args.qr)
system_scene = load(args.system)
interval_scene = load(args.interval)
schedule_scene = load(args.schedule)

if not isinstance(current, list):
    raise SystemExit("Current scenes.json must be a list.")
if menu.get("id") != MENU_ID:
    raise SystemExit("Unexpected control-menu scene ID.")
if qr.get("id") != QR_ID:
    raise SystemExit("Unexpected upload-QR scene ID.")
for scene, expected, label in (
    (system_scene, SYSTEM_ID, "system"),
    (interval_scene, INTERVAL_ID, "interval"),
    (schedule_scene, SCHEDULE_ID, "schedule"),
):
    if scene.get("id") != expected:
        raise SystemExit(f"Unexpected {label} scene ID.")

seen = {}
for index, scene in enumerate(current):
    scene_id = scene.get("id")
    if not scene_id:
        raise SystemExit(f"Scene at index {index} has no id.")
    if scene_id in seen:
        raise SystemExit(f"Duplicate existing scene id: {scene_id}")
    seen[scene_id] = index

if SLIDESHOW_ID not in seen:
    raise SystemExit("Current production scene set does not contain the expected Steve slideshow.")

merged = copy.deepcopy(current)
slide_index = seen[SLIDESHOW_ID]
slideshow = merged[slide_index]
node_ids = {node.get("id") for node in slideshow.get("nodes", [])}
edge_ids = {edge.get("id") for edge in slideshow.get("edges", [])}

generated_present = {TAP_NODE_ID, DISPATCH_NODE_ID}.intersection(node_ids) or EDGE_ID in edge_ids
if generated_present:
    required_nodes = {node["id"]: node for node in tap_route_nodes()}
    actual_nodes = {node.get("id"): node for node in slideshow.get("nodes", [])}
    for node_id, expected in required_nodes.items():
        actual = actual_nodes.get(node_id)
        if actual is None:
            raise SystemExit(f"Partial generated route exists; missing {node_id}")
        if actual.get("type") != expected["type"] or actual.get("data") != expected["data"]:
            raise SystemExit(f"Existing generated node {node_id} differs from expected touchscreen route.")
    actual_edge = next((e for e in slideshow.get("edges", []) if e.get("id") == EDGE_ID), None)
    expected_edge = tap_route_edge()
    if actual_edge is None:
        raise SystemExit("Partial generated route exists; missing generated edge.")
    for key in ("source", "sourceHandle", "target", "targetHandle", "type"):
        if actual_edge.get(key) != expected_edge[key]:
            raise SystemExit(f"Existing generated edge differs at {key}.")
else:
    existing_taps = [
        node for node in slideshow.get("nodes", [])
        if node.get("type") == "event" and node.get("data", {}).get("keyword") == "tap"
    ]
    if existing_taps:
        raise SystemExit("Slideshow already has a non-Steve tap listener; refuse to overwrite interaction semantics.")
    slideshow.setdefault("nodes", []).extend(tap_route_nodes())
    slideshow.setdefault("edges", []).append(tap_route_edge())

# Replace our own scenes idempotently, append them if this is the first install.
for desired in (menu, qr, system_scene, interval_scene, schedule_scene):
    desired_id = desired["id"]
    if desired_id in seen:
        merged[seen[desired_id]] = copy.deepcopy(desired)
    else:
        merged.append(copy.deepcopy(desired))

output = Path(args.output)
output.parent.mkdir(parents=True, exist_ok=True)
with output.open("w", encoding="utf-8") as handle:
    json.dump(merged, handle, indent=2)
    handle.write("\n")

print(f"current_scene_count={len(current)}")
print(f"merged_scene_count={len(merged)}")
print(f"preserved_unrelated_scenes={sum(1 for s in current if s.get('id') not in {SLIDESHOW_ID, MENU_ID, QR_ID, SYSTEM_ID, INTERVAL_ID, SCHEDULE_ID})}")
print(f"output={output}")
