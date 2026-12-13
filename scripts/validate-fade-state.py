#!/usr/bin/env python3
import argparse
import json

parser = argparse.ArgumentParser(description="Validate Steve fade slideshow runtime state.")
parser.add_argument("state_json")
parser.add_argument("--folder", required=True)
parser.add_argument("--order", choices=["random","alphabetical"], required=True)
parser.add_argument("--cycle", type=float, required=True)
parser.add_argument("--fade", type=float, required=True)
parser.add_argument("--scale", choices=["cover","contain","stretch","center"], required=True)
args = parser.parse_args()

with open(args.state_json, "r", encoding="utf-8") as handle:
    payload = json.load(handle)

state = payload.get("state", {})
print("sceneId:", payload.get("sceneId"))
for key in ("imageFolder","imageOrder","cycleSeconds","fadeSeconds","scalingMode"):
    print(f"{key} = {state.get(key)}")

assert state.get("imageFolder") == args.folder
assert state.get("imageOrder") == args.order
assert abs(float(state.get("cycleSeconds")) - args.cycle) < 0.001
assert abs(float(state.get("fadeSeconds")) - args.fade) < 0.001
assert state.get("scalingMode") == args.scale
print("PASS: fade runtime state matches expected configuration.")
