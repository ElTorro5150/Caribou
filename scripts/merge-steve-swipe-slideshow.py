#!/usr/bin/env python3
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

SLIDESHOW_ID = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"

parser = argparse.ArgumentParser()
parser.add_argument("current_scenes")
parser.add_argument("output")
parser.add_argument("--slideshow", default="scenes/steve-local-swipe.json")
args = parser.parse_args()

current = json.loads(Path(args.current_scenes).read_text(encoding="utf-8"))
source_doc = json.loads(Path(args.slideshow).read_text(encoding="utf-8"))
if not isinstance(current, list):
    raise SystemExit("Current scenes.json must be a list.")
if not isinstance(source_doc, list) or len(source_doc) != 1:
    raise SystemExit("Swipe slideshow source must contain exactly one scene.")
desired = source_doc[0]
if desired.get("id") != SLIDESHOW_ID:
    raise SystemExit("Unexpected swipe slideshow scene ID.")

matches = [i for i, scene in enumerate(current) if scene.get("id") == SLIDESHOW_ID]
if len(matches) != 1:
    raise SystemExit(f"Expected exactly one live slideshow scene, found {len(matches)}")

merged = copy.deepcopy(current)
merged[matches[0]] = copy.deepcopy(desired)

out = Path(args.output)
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")

for i, before in enumerate(current):
    if i == matches[0]:
        continue
    if merged[i] != before:
        raise SystemExit(f"Unrelated live scene changed at index {i}")

print(f"current_scene_count={len(current)}")
print(f"candidate_scene_count={len(merged)}")
print(f"slideshow_index={matches[0]}")
print("PASS: only the slideshow JSON value was replaced.")
