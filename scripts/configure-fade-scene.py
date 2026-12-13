#!/usr/bin/env python3
import argparse
import json

parser = argparse.ArgumentParser(description="Configure the Steve fade slideshow scene.")
parser.add_argument("template")
parser.add_argument("destination")
parser.add_argument("--folder", required=True)
parser.add_argument("--order", choices=["random","alphabetical"], required=True)
parser.add_argument("--cycle", type=float, required=True)
parser.add_argument("--fade", type=float, required=True)
parser.add_argument("--scale", choices=["cover","contain","stretch","center"], required=True)
args = parser.parse_args()

with open(args.template, "r", encoding="utf-8") as handle:
    data = json.load(handle)

scene = data[0]
fields = {field["name"]: field for field in scene["fields"]}
fields["imageFolder"]["value"] = args.folder
fields["imageOrder"]["value"] = args.order
fields["cycleSeconds"]["value"] = str(args.cycle).rstrip("0").rstrip(".")
fields["fadeSeconds"]["value"] = str(args.fade).rstrip("0").rstrip(".")
fields["scalingMode"]["value"] = args.scale

with open(args.destination, "w", encoding="utf-8") as handle:
    json.dump(data, handle, indent=2)
    handle.write("\n")

print(f"scene={scene['name']}")
print(f"folder={args.folder}")
print(f"order={args.order}")
print(f"cycleSeconds={args.cycle}")
print(f"fadeSeconds={args.fade}")
print(f"scalingMode={args.scale}")
