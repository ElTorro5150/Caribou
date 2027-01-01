"""Exercise the setup keyboard over the local FrameOS control protocol."""

from contextlib import contextmanager, nullcontext
import datetime as dt
from email.message import Message
from http.client import HTTPConnection
from http.server import HTTPServer
from io import BytesIO
import json
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from xml.etree import ElementTree


SOURCE = Path(__file__).resolve().parents[1]
PROFILE = SOURCE / "image/orange-pi-4-pro"


@contextmanager
def stub_modules(**modules):
    originals = {name: sys.modules.get(name) for name in modules}
    try:
        sys.modules.update(modules)
        yield
    finally:
        for name, original in originals.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original


class SetupTextTest(unittest.TestCase):
    def test_generated_punctuation_survives_scene_serialization(self):
        builder = runpy.run_path(str(PROFILE / "build-touch-menu.py"))
        scenes = []
        builder["add_wizard"](scenes)
        wizard, wifi = [scene["apps"]["steveLocalView"]["sources"]["app.js"]
                        for scene in json.loads(json.dumps(scenes))]
        hint = "Tab or arrows to move \u00b7 Enter to choose \u00b7 Esc to go back"
        for view in (wizard, wifi):
            self.assertIn(hint, view)
            self.assertIn('shown.trimEnd()+"\u2026"', view)
        self.assertIn('s.name+"  \u00b7  "+s.timezone+"  \u00b7  "', wizard)
        self.assertIn('"\u00b0"+unit', builder["WEATHER_BODY"])
        self.assertIn('"\u2014"', builder["WEATHER_BODY"])
        # UTF-8 punctuation misread as Windows-1252 produced stray letters in SVG text.
        for name in ("SETUP_VIEW", "WIFI_VIEW", "STATUS_VIEW", "SETTINGS_VIEW", "HOURLY_VIEW"):
            with self.subTest(view=name):
                self.assertNotRegex(builder[name], r"[\u00c2\u00c3][\u0080-\u00bf]|\u00e2\u20ac|\ufffd")


class LoopbackServer(HTTPServer):
    def shutdown_request(self, request):
        # A header rejection can finish before the test client sends its body.
        # Closing with unread bytes can discard the 403 on Windows (10053).
        # Half-close first and drain one small test payload with a time limit.
        try:
            request.shutdown(socket.SHUT_WR)
            request.settimeout(0.25)
            request.recv(4096)
        except OSError:
            pass
        finally:
            self.close_request(request)


class SetupKeyboardTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=SOURCE, prefix=".setup-keyboard-test-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.scenes = []
        self.joins = []
        self.commits = []
        self.network = {"ssid": "Test AP", "signal": 90, "mode": "personal", "active": False}
        with stub_modules(pwd=SimpleNamespace()):
            self.setup = runpy.run_path(str(PROFILE / "steveos-first-run.py"))
        setup_draft = root / "setup-draft.json"
        self.pending = pending = root / "pending"
        pending.touch()
        sync = root / "calendar-sync.timer"
        sync.touch()
        setup = self.setup["request"].__globals__
        for namespace in (self.setup, setup):
            namespace.update(DRAFT=setup_draft, PENDING=pending, ZoneInfo=lambda _: dt.timezone.utc,
                             SETTINGS_DRAFT=root / "settings-draft.json", SSMP=root, WEATHER=root / "weather.json",
                             CALENDAR=SOURCE / "image/caribou-calendar.py", CALENDAR_SYNC=sync,
                             available_timezones=lambda: {"UTC"}, commit=self.commits.append,
                             weather_search=lambda city, zone: [{"label": city + " Center"}],
                             dispatch=lambda scene, **_: self.scenes.append(scene))
        support = SimpleNamespace(atomic_json=None, load_json=lambda path: self.setup["read"](path, None),
                                  make_request=None)
        with stub_modules(fcntl=SimpleNamespace(), display_control=support):
            self.menu = runpy.run_path(str(PROFILE / "steveos-menu-power.py"))
        menu = self.menu["picker_state"].__globals__
        wifi_draft = root / "wifi-draft.json"
        menu.update(DRAFT=wifi_draft, WIFI_DIR=root, picker_lock=nullcontext,
                    scan=lambda: [self.network.copy()], load_json=support.load_json,
                    connect=lambda network, password: self.joins.append((network, password)),
                    runpy=SimpleNamespace(run_path=lambda _: self.setup))
        self.menu["picker_scan"]()

        self.server = LoopbackServer(("127.0.0.1", 0), self.menu["Handler"])
        worker = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, action, payload=None, *, headers=None, expected=200):
        request_headers = {"Host": "127.0.0.1:8788", "X-SteveOS-Action": action.split("?")[0]}
        if payload is not None:
            request_headers["Content-Type"] = "application/json"
        request_headers.update(headers or {})
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            connection.request("POST", "/" + action, json.dumps(payload) if payload is not None else None,
                               request_headers)
            response = connection.getresponse()
            content = response.read()
            self.assertEqual(response.status, expected)
            return json.loads(content) if content else None
        finally:
            connection.close()

    def key(self, key, *, shift=False, action="setup-key"):
        return self.request(action, {"key": key, "shift": shift})

    def test_name_timezone_and_weather_wizard(self):
        self.key("Clear")
        self.request("setup-key", {"text": "Kitchen 2!"})
        self.assertEqual(self.key("Backspace")["name"], "Kitchen 2")
        self.assertEqual(self.key("Tab")["keyboardFocus"], [1032, 696])
        self.assertEqual(self.key("Enter")["step"], "wifi")
        self.assertEqual(self.key("Escape")["step"], "name")
        self.key("Enter")
        self.key("Tab", shift=True)
        self.assertEqual(self.key("Enter")["step"], "timezone")
        self.key("Tab")
        self.key("ArrowRight")
        self.assertEqual(self.key("Enter")["timezone"], "America/New_York")
        self.assertEqual(self.key("Enter")["step"], "weather")
        self.request("setup-key", {"text": "Fairbanks"})
        self.assertEqual(self.key("Enter")["locations"], [{"label": "Fairbanks Center"}])
        self.assertEqual(self.key("Enter")["location"], {"label": "Fairbanks Center"})
        self.assertEqual(self.key("Enter")["step"], "review")
        self.assertTrue(self.key("Enter")["complete"])
        self.assertEqual(self.commits[0]["name"], "Kitchen 2")

    def portal_fixture(self):
        menu = self.menu["picker_state"].__globals__
        root = self.pending.parent
        ready = root / "ready"
        ready.touch()
        files = tuple(root / p for p in ("unit", "browser", "binary", "policy", "alternate"))
        for f in files:
            f.touch()
        calls = []
        menu.update(OWNER_READY=ready, PORTAL_INPUTS=files, PORTAL_BUSY=(self.pending, root / "claim"),
                    command=lambda *args: calls.append(args),
                    nm=lambda *args: "100 (connected)", touch_upload=lambda _: {"state": "idle"})
        self.setup.update(update_interlock=lambda: nullcontext(True), UPDATE_BUSY="Busy")
        self.network["active"] = True
        self.menu["picker_scan"]()
        return menu, calls

    def test_wifi_recovery_footer_fits_and_wide_save_target_works(self):
        menu, calls = self.portal_fixture()
        menu.update(RECOVERY_READY=menu["OWNER_READY"], RECOVERY_BASELINE=menu["OWNER_READY"],
                    RECOVERY_STATUS=self.pending.parent / "recovery-status.json")
        # A middle page with a saved profile shows all five controls together.
        state = menu["picker_state"]()
        state["networks"].extend(dict(self.network, active=False, ssid=f"AP {i}") for i in range(14))
        state["page"] = 1
        menu["save_picker"](state)
        payload = menu["picker_payload"](state)
        footer = sorted(b for b in payload["buttons"] if b[1] == 700)
        self.assertEqual([b[4] for b in footer],
                         ["Save Current Wi-Fi", "Previous", "Next", "Restore Saved Wi-Fi", "Scan again"])
        right = 16
        for x, _, w, _, label in footer:
            self.assertGreaterEqual(x - right, 16, label)
            right = x + w
        self.assertLessEqual(right, 1248)
        if shutil.which("node"):
            view = runpy.run_path(str(PROFILE / "build-touch-menu.py"))["WIFI_VIEW"]
            script = (view + "\nconst frameos={svg:v=>v,setState(){},setNextSleep(){}};\n"
                      "process.stdout.write(get({state:{steveWifiResponse:" + json.dumps(payload) + "}}));")
            svg = subprocess.check_output(["node", "--input-type=module", "-"], input=script,
                                          encoding="utf-8", timeout=10)
            labels = {node.text: node.attrib["font-size"] for node in ElementTree.fromstring(svg).iter()
                      if node.tag.endswith("text") and node.text}
            for button in footer:
                self.assertIn(button[4], labels)
            self.assertEqual(labels["Save Current Wi-Fi"], labels["Restore Saved Wi-Fi"])
        # This point used to turn the page instead of saving the active network.
        self.request("wifi-tap?x=320&y=730")
        self.assertEqual(calls, [("/usr/bin/systemctl", "--no-block", "start",
                                  "caribou-wifi-recovery@capture.service")])

    def test_guest_browser_requires_ready_connected_frame_and_local_tap(self):
        menu, calls = self.portal_fixture()
        url = "wifi-tap?x=780&y=50"
        buttons = lambda: [b[4] for b in self.menu["picker_payload"](self.menu["picker_state"]())["buttons"]]
        self.assertNotIn("Guest Sign-in", buttons())
        self.request(url)
        self.pending.unlink()
        self.assertIn("Guest Sign-in", buttons())
        self.request(url, headers={"Origin": "https://other.invalid"}, expected=403)
        self.request(url, headers={"Host": "other.invalid"}, expected=403)
        self.request("portal", expected=403)
        self.assertFalse(calls)
        self.assertIn("Opening", self.request(url)["message"])
        self.assertEqual(calls, [("/usr/bin/systemctl", "--no-block", "start", "steveos-portal.service")])
        self.network["active"] = False
        self.menu["picker_scan"]()
        self.assertNotIn("Guest Sign-in", buttons())

    def test_guest_browser_interlocks(self):
        menu, calls = self.portal_fixture()
        self.pending.unlink()
        state = self.menu["picker_state"]()
        can = self.menu["guest_available"]
        for extra in ({"selected": 0}, {"joinStarted": 1}, {"confirmRecovery": True},
                      {"recoveryStarted": menu["time"].time(), "recoveryRequest": "capture"}):
            self.assertFalse(can({**state, **extra}))
        self.setup["update_interlock"] = lambda: nullcontext(False)
        self.assertEqual(self.menu["open_guest"](state), "Busy")
        self.setup["update_interlock"] = lambda: nullcontext(True)
        menu["touch_upload"] = lambda _: {"state": "active"}
        self.assertIn("Upload", self.menu["open_guest"](state))
        menu["touch_upload"] = lambda _: {"state": "idle"}
        menu["nm"] = lambda *args: "30 (disconnected)"
        self.assertIn("disconnected", self.menu["open_guest"](state))
        menu["PORTAL_INPUTS"][-1].unlink()
        self.assertFalse(can(state))
        self.assertFalse(calls)

    def test_wifi_secret_round_trip_join_and_escape(self):
        self.key("Enter")
        self.key("Enter")
        action = "wifi-setup-key"
        self.assertEqual(self.key("Tab", action=action)["keyboardFocus"], [32, 124])
        self.assertEqual(self.key("Enter", action=action)["network"], "Test AP")
        self.assertIsNone(self.key("Escape", action=action)["network"])
        self.key("Enter", action=action)
        self.request(action, {"text": "join"})
        self.request(action, {"text": "Fixt#re[] "})
        self.key("Backspace", action=action)
        self.assertEqual(self.menu["picker_state"]()["password"], "joinFixt#re[]")
        self.key("Tab", action=action)
        self.key("ArrowRight", action=action)
        response = self.key("Enter", action=action)
        self.assertTrue(response["passwordVisible"])
        self.assertEqual(response["passwordLength"], 13)
        self.assertNotIn("password", response)
        self.assertNotIn("Fixt#re", json.dumps(response))
        response = self.request(action, {"text": "!"})
        self.assertNotIn("password", response)
        self.assertEqual(response["passwordLength"], 14)
        self.assertTrue(self.key("Enter", action=action)["joining"])
        self.key("Escape", action=action)
        self.request("setup-status")
        self.assertEqual(self.joins, [(self.network, "joinFixt#re[]!")])
        self.assertEqual(self.scenes, [self.setup["WIFI_SCENE"], self.setup["SETUP_SCENE"]])

    def test_rejects_origin_headers_queries_malformed_or_out_of_step_input(self):
        action = "wifi-setup-key"
        self.request(action, {"text": "hello"}, expected=409)
        for headers in ({"Origin": "http://example.test"}, {"Sec-Fetch-Site": "same-origin"},
                        {"Host": "other-host:8788"}):
            self.request(action, {"text": "hello"}, headers=headers, expected=403)
        self.request(action + "?raw=hello", {"text": "hello"}, expected=403)
        self.request(action, {"text": "\n"}, expected=400)
        self.request(action, {"key": "Tab", "shift": False, "password": "fixture"}, expected=400)

    def test_calendar_keyboard_routes_to_the_existing_private_connection(self):
        self.pending.unlink()
        action = "settings-calendar-key"
        settings = self.setup["settings_request"].__globals__
        writes = []

        def frame_api(path, value, *, timeout):
            writes.append((path, value))

        settings["frame_settings_api"] = frame_api
        self.request("settings-open-calendar")
        self.request(action, {"text": "rejected"}, headers={"Origin": "https://example.test"}, expected=403)
        self.assertEqual(self.key("Enter", action=action)["step"], "calendar-guide")
        self.assertEqual(self.key("Enter", action=action)["step"], "calendar-connect")
        url = "https://calendar.google.com/calendar/ical/calendar%40example.com/private-token/Cal.ics"
        self.request(action, {"text": "discarded"})
        self.key("Clear", action=action)
        for offset in range(0, len(url), 16):
            page = self.request(action, {"text": url[offset:offset + 16]})
        self.assertNotIn("private-token", json.dumps(page))
        self.assertEqual(self.key("Escape", action=action)["step"], "calendar")
        self.assertEqual(writes, [])
        self.assertEqual(self.key("Enter", action=action)["step"], "calendar-guide")
        self.key("Enter", action=action)
        for offset in range(0, len(url), 16):
            self.request(action, {"text": url[offset:offset + 16]})
        self.request(action, {"text": "X"})
        self.key("Backspace", action=action)
        page = self.key("Enter", action=action)
        self.assertEqual(page["step"], "calendar")
        self.assertIn("Calendar link saved", page["message"])
        self.assertEqual(writes, [("/internal/touch/calendar", {"provider": "google", "url": url})])
        self.assertNotIn("private-token", settings["SETTINGS_DRAFT"].read_text(encoding="utf-8"))
        self.key("Escape", action=action)
        self.assertEqual(self.scenes[-1], self.setup["SLIDESHOW"])

    def test_truncated_keyboard_body_is_rejected(self):
        handler = self.menu["Handler"].__new__(self.menu["Handler"])
        handler.rfile = BytesIO(b'{"text":"fixture"}')
        handler.headers = Message()
        handler.headers["Content-Type"] = "application/json"
        handler.headers["Content-Length"] = "19"
        with self.assertRaisesRegex(ValueError, "Incomplete keyboard input body"):
            handler.keyboard_input(self.setup["KEYBOARD_KEYS"])

    def test_key_handlers_are_only_in_first_run_scenes(self):
        builder = runpy.run_path(str(PROFILE / "build-touch-menu.py"))
        scenes = []
        builder["add_wizard"](scenes)
        for scene, action in zip(scenes, ("setup-key", "wifi-setup-key"), strict=True):
            event_names = {node["data"]["keyword"] for node in scene["nodes"] if node["type"] == "event"}
            self.assertTrue({"keyDown", "textInput", "tap"} <= event_names)
            entry = scene["apps"]["steveLocalKey"]["sources"]["app.js"]
            self.assertIn('body:JSON.stringify(input)', entry)
            self.assertIn(f'keyboardRequest("{action}",input)', entry)
            self.assertNotIn('frameos.log', entry)
        standard_wifi = builder["wifi_scene"](builder["WIFI"], "Wi-Fi")
        self.assertNotIn("steveLocalKey", standard_wifi["apps"])


if __name__ == "__main__":
    unittest.main()
