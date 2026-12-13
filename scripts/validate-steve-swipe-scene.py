#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

SLIDESHOW_ID = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
MENU_ID = "4607bd7e-9825-5284-be7d-5e51f4815345"

parser = argparse.ArgumentParser()
parser.add_argument("scene", nargs="?", default="scenes/steve-local-swipe.json")
args = parser.parse_args()

doc = json.loads(Path(args.scene).read_text(encoding="utf-8"))
assert isinstance(doc, list) and len(doc) == 1, "swipe source must contain exactly one scene"
scene = doc[0]
assert scene.get("id") == SLIDESHOW_ID
assert scene.get("settings", {}).get("execution") == "interpreted"
assert scene.get("settings", {}).get("backgroundColor") == "#000000"

fields = {field["name"]: field for field in scene.get("fields", [])}
assert fields["imageOrder"]["value"] == "random"
assert fields["scalingMode"]["value"] == "contain"
assert float(fields["cycleSeconds"]["value"]) == 300.0
assert fields["cycleSeconds"]["role"] == "refreshInterval"
assert fields["cycleSeconds"]["persist"] == "disk"
assert float(fields["fadeSeconds"]["value"]) < 0
for name in ("playlist", "playlistSignature", "swipeIndex", "currentFilename"):
    assert fields[name]["persist"] == "disk"
    assert fields[name]["access"] == "private"
assert fields["navCommand"]["persist"] == "memory"
assert fields["navCommand"]["access"] == "private"
assert fields["navCommand"]["value"] == "hold"
for name in ("weatherEnabled", "weatherCorner", "weatherRefreshNonce"):
    assert fields[name]["persist"] == "memory"
    assert fields[name]["access"] == "private"
assert fields["weatherEnabled"]["value"] == "false"
assert fields["weatherCorner"]["value"] == "lower-right"

nodes = {node["id"]: node for node in scene.get("nodes", [])}
assert len(nodes) == len(scene.get("nodes", [])), "duplicate node IDs"

assert nodes["render-event"]["data"]["keyword"] == "render"
assert nodes["open-event"]["data"]["keyword"] == "open"
assert nodes["steve-control-tap"]["data"]["keyword"] == "tap"
assert nodes["weather-if"]["data"]["keyword"] == "logic/ifElse"
assert nodes["weather-refresh"]["data"]["keyword"] == "steveWeatherRefresh"
assert nodes["weather-render-after-refresh"]["data"]["keyword"] == "render"
assert nodes["swipe-left"]["data"] == {"keyword": "swipe", "config": {"direction": "left"}}
assert nodes["swipe-right"]["data"] == {"keyword": "swipe", "config": {"direction": "right"}}
assert nodes["set-next"]["data"]["keyword"] == "logic/setAsState"
assert nodes["set-next"]["data"]["config"]["stateKey"] == "navCommand"
assert nodes["set-prev"]["data"]["config"]["stateKey"] == "navCommand"
assert nodes["set-hold"]["data"]["config"]["stateKey"] == "navCommand"
assert nodes["render-after-next"]["data"]["keyword"] == "render"
assert nodes["render-after-prev"]["data"]["keyword"] == "render"
assert nodes["steve-control-open-menu"]["data"]["keyword"] == "setCurrentScene"
assert nodes["steve-control-open-menu"]["data"]["config"]["sceneId"] == MENU_ID

keywords = {node.get("data", {}).get("keyword") for node in scene.get("nodes", [])}
assert "data/localImage" not in keywords
assert "render/opacity" not in keywords
assert "logic/nextSleepDuration" not in keywords
assert "steveSwipeSlideshow" in keywords
assert "steveWeatherOverlay" in keywords
assert "steveWeatherRefresh" in keywords
assert "render/image" in keywords

for node in scene.get("nodes", []):
    if node.get("type") == "dispatch":
        assert node.get("data", {}).get("keyword") in {"setCurrentScene", "render"}

edge_keys = {
    (edge.get("source"), edge.get("sourceHandle"), edge.get("target"), edge.get("targetHandle"))
    for edge in scene.get("edges", [])
}
for required in (
    ("render-event", "next", "render-image", "prev"),
    ("steve-slideshow-data", "fieldOutput", "render-image", "fieldInput/image"),
    ("state-scale", "fieldOutput", "render-image", "fieldInput/placement"),
    ("steve-control-tap", "next", "weather-if", "prev"),
    ("weather-hit", "fieldOutput", "weather-if", "fieldInput/condition"),
    ("weather-if", "field/thenNode", "weather-refresh", "prev"),
    ("weather-refresh", "next", "weather-render-after-refresh", "prev"),
    ("weather-if", "field/elseNode", "steve-control-open-menu", "prev"),
    ("render-image", "next", "weather-overlay-render", "prev"),
    ("weather-overlay-data", "fieldOutput", "weather-overlay-render", "fieldInput/image"),
    ("swipe-left", "next", "set-next", "prev"),
    ("next-value", "fieldOutput", "set-next", "fieldInput/valueString"),
    ("set-next", "next", "render-after-next", "prev"),
    ("swipe-right", "next", "set-prev", "prev"),
    ("prev-value", "fieldOutput", "set-prev", "fieldInput/valueString"),
    ("set-prev", "next", "render-after-prev", "prev"),
    ("open-event", "next", "set-hold", "prev"),
):
    assert required in edge_keys, f"missing edge {required}"

apps = scene.get("apps", {})
app = apps.get("steveSwipeSlideshow")
assert isinstance(app, dict)
assert app.get("category") == "data"
assert app.get("output") == [{"name": "image", "type": "image"}]
sources = app.get("sources", {})
config = json.loads(sources["config.json"])
assert config["category"] == "data"
assert config["output"] == [{"name": "image", "type": "image"}]
source = sources["app.js"]
for required in (
    'frameos.listAssets("")',
    'frameos.loadAssetImage(filename)',
    'frameos.setState("playlist"',
    'frameos.setState("swipeIndex"',
    'frameos.setState("currentFilename"',
    'command === "prev"',
    'command === "hold"',
):
    assert required in source, f"slideshow app missing {required}"

for forbidden in (
    "fetchJson(",
    "fetchText(",
    "httpRequest(",
    "writeAsset(",
    "appendAsset(",
    "deleteAsset(",
    "readAsset(",
    "openAssetStream(",
    "createStream(",
):
    assert forbidden not in source, f"slideshow app unexpectedly contains {forbidden}"

weather_app = apps.get("steveWeatherOverlay")
assert isinstance(weather_app, dict)
assert weather_app.get("category") == "data"
assert weather_app.get("output") == [{"name": "image", "type": "image"}]
weather_source = weather_app.get("sources", {}).get("app.js", "")
for required in (
    'http://127.0.0.1:5151/internal/weather',
    'frameos.fetchJson(WEATHER_URL)',
    'frameos.svg(',
    'frameos.setState("weatherEnabled"',
    'frameos.setState("weatherCorner"',
):
    assert required in weather_source, f"weather overlay missing {required}"
assert "https://api.weather.gov" not in weather_source, "overlay must use only the local weather cache"

refresh_app = apps.get("steveWeatherRefresh")
assert isinstance(refresh_app, dict)
assert refresh_app.get("category") == "logic"
refresh_source = refresh_app.get("sources", {}).get("app.js", "")
assert 'http://127.0.0.1:5151/internal/weather/refresh' in refresh_source
assert 'frameos.httpRequest(REFRESH_URL' in refresh_source
assert 'export function run(' in refresh_source
assert {'photoDueAt','photoCycleSeconds','weatherBounds'} <= {f['name'] for f in scene['fields']}

print("PASS: swipe slideshow has persistent random navigation with no fade or network/file mutation.")
print("PASS: taps route weather-badge refresh or menu; left/right swipe listeners remain independent.")
print("PASS: swipe handlers explicitly request one render because Steve's live swipe policy is renderAfter=never.")
print("PASS: cycleSeconds is the FrameOS refresh interval; no legacy 100ms fade loop remains.")

