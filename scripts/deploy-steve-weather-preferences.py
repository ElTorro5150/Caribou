#!/usr/bin/env python3
"""Replace only reviewed overlay code; retain live scene wiring and settings."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

repo=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("swipe_deploy",repo/"scripts/deploy-steve-swipe-slideshow.py")
helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
release=Path("/srv/frameos/current").resolve(strict=True)
scenes_path=release/"scenes.json"
candidate=json.loads((repo/"scenes/steve-local-swipe.json").read_text())[0]
reviewed=json.loads(subprocess.check_output(["git","show","79e158af935ac95226a2fb57e77801cf6bc36f50:scenes/steve-local-swipe.json"]))[0]
live=json.loads(scenes_path.read_text())
slide=next(scene for scene in live if scene["id"]==helper.SLIDESHOW_ID)
old=slide["apps"]["steveWeatherOverlay"]
new=candidate["apps"]["steveWeatherOverlay"]
if old not in [reviewed["apps"]["steveWeatherOverlay"],new]:
    raise RuntimeError("Live weather overlay differs from reviewed baseline; preserve it")
field=next(f for f in candidate["fields"] if f["name"]=="weatherCornerSeed")
existing=next((f for f in slide["fields"] if f["name"]==field["name"]),None)
if existing is not None and existing!=field:raise RuntimeError("Random seed field differs")
if old==new and existing==field:
    print("Weather overlay already current");sys.exit(0)
if helper.states(release/"frame.json").get("sceneId")!=helper.SLIDESHOW_ID:
    raise RuntimeError("Slideshow must be active before the overlay update")
before=helper.assets_hash()
backup=release/("scenes.json.pre-weather-preferences-"+str(time.time_ns()))
shutil.copy2(scenes_path,backup)
slide["apps"]["steveWeatherOverlay"]=new
if existing is None:slide["fields"].append(field)
temp=scenes_path.with_name("scenes.weather-preferences.tmp")
try:
    with temp.open("x",encoding="utf-8") as handle:json.dump(live,handle,ensure_ascii=False,indent=2);handle.write("\n")
    os.chmod(temp,scenes_path.stat().st_mode&0o777)
    os.replace(temp,scenes_path)
    helper.restart_frameos(release/"frameos")
    healthy=helper.wait_for_swipe_scene(release/"frame.json")
    helper.verify_swipe_round_trip(release/"frame.json",healthy)
    if helper.assets_hash()!=before:raise RuntimeError("Protected photo hash changed")
    print("PASS: weather preference overlay installed; photos and swipe round trip verified")
    print("rollback_snapshot="+str(backup))
except Exception:
    helper.atomic_replace(backup,scenes_path)
    helper.restart_frameos(release/"frameos")
    raise
finally:temp.unlink(missing_ok=True)
