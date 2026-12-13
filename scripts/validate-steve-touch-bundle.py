#!/usr/bin/env python3
import argparse
import json

SLIDESHOW_ID = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
MENU_ID = "4607bd7e-9825-5284-be7d-5e51f4815345"
QR_ID = "51505150-5150-4515-8515-515051505150"
SYSTEM_ID = "51505150-5150-4515-8515-53595354454d"
INTERVAL_ID = "51505150-5150-4515-8515-494e5452564c"
SCHEDULE_ID = "51505150-5150-4515-8515-534348454455"
QR_URL = "https://steve.local:5150"
FORBIDDEN_DISPATCH = {"restart", "reboot", "reload", "uploadScenes", "turnOff", "turnOn"}

parser = argparse.ArgumentParser(description="Validate the generated Steve touchscreen scene bundle.")
parser.add_argument("bundle")
parser.add_argument("--allow-extra-scenes", action="store_true")
args = parser.parse_args()

with open(args.bundle, "r", encoding="utf-8") as handle:
    scenes = json.load(handle)

assert isinstance(scenes, list), "bundle must be a scene list"
by_id = {scene["id"]: scene for scene in scenes}
required_ids = {SLIDESHOW_ID, MENU_ID, QR_ID, SYSTEM_ID, INTERVAL_ID, SCHEDULE_ID}
if args.allow_extra_scenes:
    assert required_ids.issubset(by_id), f"required scene ids missing: {required_ids - set(by_id)}"
else:
    assert len(scenes) == 6, f"expected 6 scenes, got {len(scenes)}"
    assert set(by_id) == required_ids, f"unexpected scene ids: {set(by_id)}"

def nodes(scene):
    return {node["id"]: node for node in scene.get("nodes", [])}

def edges(scene):
    return scene.get("edges", [])

def node_by(scene, *, node_type=None, keyword=None):
    found = []
    for node in scene.get("nodes", []):
        if node_type is not None and node.get("type") != node_type:
            continue
        if keyword is not None and node.get("data", {}).get("keyword") != keyword:
            continue
        found.append(node)
    return found

def has_edge(scene, source, target, source_handle=None):
    for edge in edges(scene):
        if edge.get("source") != source or edge.get("target") != target:
            continue
        if source_handle is not None and edge.get("sourceHandle") != source_handle:
            continue
        return True
    return False

# Production slideshow behavior must remain intact.
slideshow = by_id[SLIDESHOW_ID]
fields = {field["name"]: field for field in slideshow.get("fields", [])}
assert fields["imageFolder"]["value"] == "/srv/assets"
assert fields["imageOrder"]["value"] == "random"
assert float(fields["cycleSeconds"]["value"]) == 300.0
assert float(fields["fadeSeconds"]["value"]) == 1.5
assert fields["scalingMode"]["value"] == "contain"

slide_nodes = nodes(slideshow)
assert slide_nodes["steve-control-tap"]["data"]["keyword"] == "tap"
assert slide_nodes["steve-control-open-menu"]["data"]["keyword"] == "setCurrentScene"
assert slide_nodes["steve-control-open-menu"]["data"]["config"]["sceneId"] == MENU_ID
assert has_edge(slideshow, "steve-control-tap", "steve-control-open-menu", "next")

# Control-menu state, timeout, routes, labels and hit boxes.
menu = by_id[MENU_ID]
menu_fields = {field["name"]: field for field in menu.get("fields", [])}
assert menu_fields["openedAt"]["persist"] == "memory"
assert menu_fields["openedAt"]["access"] == "private"
menu_nodes = nodes(menu)

assert ">= 30" in menu_nodes["menu-timeout-code"]["data"]["codeJS"]
assert menu_nodes["menu-sleep"]["data"]["keyword"] == "logic/nextSleepDuration"
assert float(menu_nodes["menu-sleep"]["data"]["config"]["duration"]) == 30.0
assert menu_nodes["menu-timeout-home"]["data"]["config"]["sceneId"] == SLIDESHOW_ID
assert menu_nodes["menu-upload-go"]["data"]["config"]["sceneId"] == QR_ID
assert menu_nodes["menu-resume-go"]["data"]["config"]["sceneId"] == SLIDESHOW_ID
assert menu_nodes["menu-system-go"]["data"]["config"]["sceneId"] == SYSTEM_ID

upload_hit = menu_nodes["menu-upload-hit"]["data"]["codeJS"]
resume_hit = menu_nodes["menu-resume-hit"]["data"]["codeJS"]
system_hit = menu_nodes["menu-system-hit"]["data"]["codeJS"]
for token in ("x >= 32", "x < 500", "y >= 32", "y < 212"):
    assert token in upload_hit, f"upload hitbox missing {token}"
for token in ("x >= 524", "x < 992", "y >= 32", "y < 212"):
    assert token in resume_hit, f"resume hitbox missing {token}"
for token in ("x >= 524", "x < 992", "y >= 236", "y < 416"):
    assert token in system_hit, f"system hitbox missing {token}"

assert "UPLOAD PHOTOS" in menu_nodes["menu-upload-text"]["data"]["config"]["text"]
assert "RESUME" in menu_nodes["menu-resume-text"]["data"]["config"]["text"]
assert "STATUS" in menu_nodes["menu-status-text"]["data"]["config"]["text"]
assert "Coming soon" in menu_nodes["menu-status-text"]["data"]["config"]["text"]
assert "SYSTEM" in menu_nodes["menu-system-text"]["data"]["config"]["text"]
assert "Settings" in menu_nodes["menu-system-text"]["data"]["config"]["text"]
for node_id in ("menu-upload-text", "menu-resume-text", "menu-status-text", "menu-system-text"):
    text_value = menu_nodes[node_id]["data"]["config"]["text"]
    assert "\\n" not in text_value, f"{node_id} still contains a literal \\\\n sequence"
    assert "\n" in text_value, f"{node_id} should contain a real newline"

# QR screen contains only the ordinary public uploader URL and returns safely.
qr = by_id[QR_ID]
qr_fields = {field["name"]: field for field in qr.get("fields", [])}
assert qr_fields["openedAt"]["persist"] == "memory"
qr_nodes = nodes(qr)
assert ">= 75" in qr_nodes["qr-timeout-code"]["data"]["codeJS"]
assert float(qr_nodes["qr-sleep"]["data"]["config"]["duration"]) == 75.0
assert qr_nodes["qr-timeout-home"]["data"]["config"]["sceneId"] == SLIDESHOW_ID
assert qr_nodes["qr-back-go"]["data"]["config"]["sceneId"] == MENU_ID
assert qr_nodes["qr-data"]["data"]["keyword"] == "data/qr"
assert qr_nodes["qr-data"]["data"]["config"]["code"] == QR_URL
assert "?" not in qr_nodes["qr-data"]["data"]["config"]["code"]
assert "#" not in qr_nodes["qr-data"]["data"]["config"]["code"]
assert "Face ID" in qr_nodes["qr-info-text"]["data"]["config"]["text"]
assert QR_URL in qr_nodes["qr-info-text"]["data"]["config"]["text"]
qr_info_text = qr_nodes["qr-info-text"]["data"]["config"]["text"]
assert "\\n" not in qr_info_text, "QR instructions still contain literal \\\\n sequences"
assert "\n" in qr_info_text, "QR instructions should contain real newlines"
assert ">= 450" in qr_nodes["qr-back-hit"]["data"]["codeJS"]

# Touchscreen System is intentionally tiny: complex configuration belongs in
# the authenticated phone SSMP. Steve offers Phone Control, Wi-Fi Connect, and Back.
system_scene = by_id[SYSTEM_ID]
system_nodes = nodes(system_scene)
assert float(system_scene.get("settings", {}).get("refreshInterval")) == 3600.0
assert system_nodes["go-ssmp"]["data"]["config"]["sceneId"] == QR_ID
assert system_nodes["go-back"]["data"]["config"]["sceneId"] == MENU_ID
assert "PHONE CONTROL" in system_nodes["text-ssmp"]["data"]["config"]["text"]
assert "Photos & Settings" in system_nodes["text-ssmp"]["data"]["config"]["text"]
assert "WIFI CONNECT" in system_nodes["text-wifi"]["data"]["config"]["text"]
assert system_nodes["grid"]["data"]["config"]["rows"] == "3"
assert system_nodes["launch-wifi"]["data"]["keyword"] == "steveWifiLaunch"
assert "Main Menu" in system_nodes["text-back"]["data"]["config"]["text"]
for obsolete in ("go-interval", "go-schedule", "text-restart", "text-reboot", "text-shutdown"):
    assert obsolete not in system_nodes, f"obsolete touchscreen settings node remains: {obsolete}"

interval = by_id[INTERVAL_ID]
assert float(interval.get("settings", {}).get("refreshInterval")) == 3600.0
interval_fields = {field["name"]: field for field in interval.get("fields", [])}
assert interval_fields["selectedCycle"]["persist"] == "disk"
assert float(interval_fields["selectedCycle"]["value"]) == 300.0
interval_nodes = nodes(interval)
expected_intervals = {15, 30, 60, 300, 900, 1200, 1800, 3600}
actual_intervals = set()
for node in node_by(interval, node_type="dispatch", keyword="setCurrentScene"):
    config = node.get("data", {}).get("config", {})
    if config.get("sceneId") == SLIDESHOW_ID:
        state = config.get("state") or {}
        actual_intervals.add(int(state["cycleSeconds"]))
        assert int(state["refreshInterval"]) == int(state["cycleSeconds"])
assert actual_intervals == expected_intervals, (actual_intervals, expected_intervals)
assert interval_nodes["go-back"]["data"]["config"]["sceneId"] == SYSTEM_ID
for seconds in expected_intervals:
    label_node = interval_nodes[f"label-v{seconds}"]
    assert "CURRENT\\n" in label_node["data"]["codeJS"], f"selected marker missing for {seconds}"

# Display schedule is intentionally lightweight on Steve. Exact editing moved
# to the authenticated iPhone uploader after the touchscreen keypad proved too
# expensive for the Sonic Pad's interpreted scene engine.
schedule = by_id[SCHEDULE_ID]
assert float(schedule.get("settings", {}).get("refreshInterval")) == 3600.0
schedule_fields = {field["name"]: field for field in schedule.get("fields", [])}
for name in ("scheduleEnabled","wakeHour","wakeMinute","sleepHour","sleepMinute"):
    field = schedule_fields[name]
    assert field["persist"] == "disk"
    assert field["access"] == "public"

schedule_nodes = nodes(schedule)
assert schedule_nodes["go-back"]["data"]["config"]["sceneId"] == SYSTEM_ID
panel_text = schedule_nodes["panel"]["data"]["config"]["text"]
assert "DISPLAY SCHEDULE" in panel_text
assert "Wake 07:30" in panel_text
assert "Sleep 19:30" in panel_text
assert "Edit times on iPhone" in panel_text
assert "\\n" not in panel_text, "display schedule contains literal \\n text"
assert "\n" in panel_text, "display schedule should contain real line breaks"
assert not any(node_id.startswith("edit-") for node_id in schedule_nodes)

# Scene code may render or switch scenes, but must not gain device-command power.
scene_ids = set(by_id)
for scene in (slideshow, menu, qr, system_scene, interval, schedule):
    seen_node_ids = set()
    for node in scene.get("nodes", []):
        node_id = node["id"]
        assert node_id not in seen_node_ids, f"duplicate node id {node_id} in {scene['name']}"
        seen_node_ids.add(node_id)
        if node.get("type") != "dispatch":
            continue
        keyword = node.get("data", {}).get("keyword")
        assert keyword not in FORBIDDEN_DISPATCH, f"forbidden dispatch {keyword} in {scene['name']}"
        assert keyword in {"render", "setCurrentScene"}, f"unexpected dispatch {keyword}"
        if keyword == "setCurrentScene":
            target = node.get("data", {}).get("config", {}).get("sceneId")
            assert target in scene_ids, f"scene switch points outside bundle: {target}"

print("PASS: Steve touchscreen bundle preserves slideshow settings and photos path.")
print("PASS: tap -> menu -> QR/resume routes are structurally valid.")
print("PASS: menu idle timeout=30s; QR idle timeout=75s.")
print("PASS: QR contains public URL only; no bearer/pairing secret.")
print("PASS: System/interval/display-schedule scenes are structurally valid.")
print("PASS: no restart/reboot/reload/uploadScenes/turnOn/turnOff dispatch was added.")

