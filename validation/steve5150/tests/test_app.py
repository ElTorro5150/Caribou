from __future__ import annotations

import errno
import io
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from pathlib import Path

from PIL import Image

from steve5150.app import SESSION_COOKIE, create_app
from steve5150 import db


def image_bytes(fmt: str, size=(1600, 1200), color=(32, 96, 160)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
    return buffer.getvalue()


PNG = image_bytes("PNG", size=(1200, 1600), color=(220, 80, 40))
JPEG = image_bytes("JPEG", size=(1600, 1200), color=(40, 160, 80))


class Steve5150AppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.db_path = root / "state.sqlite3"
        self.assets = root / "assets"
        self.staging = root / "staging"
        self.schedule_file = root / "display_schedule.json"
        self.weather_settings_file = root / "weather_settings.json"
        self.weather_cache_file = root / "weather_cache.json"
        self.origin = "https://steve.local:5150"
        self.app = create_app(
            {
                "TESTING": True,
                "BACKUP_DIR": str(root / "backups"),
                "DATABASE": str(self.db_path),
                "ASSETS_DIR": str(self.assets),
                "STAGING_DIR": str(self.staging),
                "ORIGIN": self.origin,
                "RP_ID": "steve.local",
                "MIN_FREE_BYTES": 0,
                "MAX_FILE_BYTES": 1024 * 1024,
                "MAX_BATCH_BYTES": 4 * 1024 * 1024,
                "SESSION_TTL_SECONDS": 900,
                "DISPLAY_SCHEDULE_FILE": str(self.schedule_file),
                "DISPLAY_CONTROL_FILE": str(root / "display_control.json"),
                "DISPLAY_CONTROL_STATUS": str(root / "display_status.json"),
                "FRAMEOS_FRAME_JSON": str(root / "frame.json"),
                "FRAMEOS_BASE_URL": "http://127.0.0.1:1",
                "WEATHER_SETTINGS_FILE": str(self.weather_settings_file),
                "WEATHER_CACHE_FILE": str(self.weather_cache_file),
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def origin_headers(self):
        return {"Origin": self.origin}

    def authenticate_test_client(self, device_name="My phone"):
        credential_id = "dGVzdC1jcmVkZW50aWFs"
        db.add_credential(
            self.db_path,
            credential_id=credential_id,
            public_key=b"not-used-by-upload-tests",
            sign_count=0,
            transports=["internal"],
            device_name=device_name,
            aaguid=None,
            backed_up=False,
        )
        token = db.create_session(self.db_path, credential_id, ttl_seconds=900)
        self.client.set_cookie(SESSION_COOKIE, token)
        return credential_id

    def test_health_is_public_and_small(self):
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["service"], "steve-5150")

    def test_local_voice_switch_has_separate_revocable_screen_only_key(self):
        self.app.config["CARIBOU_INTEGRATIONS"] = True
        base = self.origin
        admin = {"Origin": base}
        route = "/api/integrations"
        self.assertEqual(self.client.post(route, json={"action": "voice-create"}, base_url=base, headers=admin).status_code, 401)
        self.authenticate_test_client()
        cookie = self.client.get_cookie(SESSION_COOKIE)
        self.client.set_cookie(SESSION_COOKIE, cookie.value, domain="steve.local")
        result = self.client.post(route, json={"action": "voice-create"}, base_url=base, headers=admin)
        self.assertEqual(result.status_code, 200)
        token = result.get_json()["token"]
        self.assertNotIn(token, self.db_path.with_name("voice-key.json").read_text())
        self.assertNotIn("token", self.client.get(route, base_url=base).get_json())
        headers = {"Authorization": f"Bearer {token}", "X-Forwarded-For": "192.168.123.10"}
        endpoint = "/integrations/screen"
        external = {**headers, "X-Forwarded-For": "100.72.50.1"}
        self.assertEqual(self.client.get(endpoint, base_url=base, headers=external).status_code, 401)
        self.assertEqual(self.client.get(endpoint, base_url="https://tailnet.example:5150", headers=headers).status_code, 404)
        with patch("steve5150.app.display_control.status_payload", return_value={"ready": True, "screenAwake": False}):
            self.assertEqual(self.client.get(endpoint, base_url=base, headers=headers).get_json(), {"on": False})
        with patch("steve5150.app.display_control.status_payload", return_value={"ready": True, "timezoneSupported": True}), \
                patch("steve5150.display_control.boot_id", return_value="test-boot"):
            response = self.client.post(endpoint, base_url=base, headers=headers, json={"on": True})
            self.assertEqual(response.status_code, 202)
            self.assertEqual(response.get_json()["mode"], "awake")
        self.client.post(route, base_url=base, headers=admin, json={"action": "voice-disable"})
        self.assertEqual(self.client.get(endpoint, base_url=base, headers=headers).status_code, 401)

    def test_tailnet_setup_requires_session_and_exact_origin(self):
        with patch('steve5150.app.tailscale_control.request_action') as action:
            self.assertEqual(self.client.get('/api/remote-access').status_code,401)
            self.assertEqual(self.client.post('/api/remote-access',json={'action':'begin-login','confirmation':'Sign in'},headers=self.origin_headers()).status_code,401)
            self.authenticate_test_client()
            self.assertEqual(self.client.post('/api/remote-access',json={'action':'begin-login','confirmation':'Sign in'},headers={'Origin':'https://other.invalid'}).status_code,403)
            action.assert_not_called()

    def test_tailnet_remote_session_cannot_change_account_or_issue_invite(self):
        self.authenticate_test_client();self.app.config.update(RP_ID='steve.example.ts.net',ORIGIN='https://steve.example.ts.net')
        with patch('steve5150.app.tailscale_control.request_action') as action,patch('steve5150.app.tailscale_control.status',return_value={}) as status:
            for path in ('/api/remote-access','/api/remote-access/invite'):
                self.assertEqual(self.client.post(path,json={'confirmation':'Pair'},headers={'Origin':'https://steve.example.ts.net'}).status_code,403)
            self.assertFalse(self.client.get('/api/remote-access').get_json()['localOwner'])
            status.assert_called_once_with(owner=False);action.assert_not_called()

    def test_tailnet_local_owner_scope_uses_provisioned_hostname(self):
        self.authenticate_test_client();self.app.config.update(RP_ID='synthetic-frame.local',ORIGIN='https://synthetic-frame.local:5150')
        with patch('steve5150.app.tailscale_control.status',return_value={}) as status:
            self.assertTrue(self.client.get('/api/remote-access').get_json()['localOwner'])
            status.assert_called_once_with(owner=True)

    def test_tailnet_owner_signin_returns_private_local_qr(self):
        self.authenticate_test_client()
        with patch('steve5150.app.tailscale_control.status',return_value={'loginUrl':'https://login.tailscale.com/a/synthetic123'}):
            response=self.client.get('/api/remote-access');value=response.get_json()
            self.assertTrue(value['remoteAccess']['loginQr'].startswith('data:image/png;base64,'))
            self.assertEqual(response.headers['Cache-Control'],'no-store')
            self.assertEqual(response.headers['Referrer-Policy'],'no-referrer')

    def test_tailnet_connected_status_has_ordinary_nonpairing_qr(self):
        self.authenticate_test_client()
        with patch('steve5150.app.tailscale_control.status',return_value={'webEnabled':True,'url':'https://steve.example.ts.net'}):
            value=self.client.get('/api/remote-access').get_json()['remoteAccess']
            self.assertTrue(value['accessQr'].startswith('data:image/png;base64,'));self.assertNotIn('pair=',value['url'])

    def test_tailnet_invite_requires_ready_web_and_confirmation(self):
        self.authenticate_test_client()
        with patch('steve5150.app.tailscale_control.status',return_value={'webEnabled':False}):
            self.assertEqual(self.client.post('/api/remote-access/invite',json={'confirmation':'Pair'},headers=self.origin_headers()).status_code,409)
        with patch('steve5150.app.tailscale_control.status',return_value={'webEnabled':True,'url':'https://steve.example.ts.net'}):
            self.assertEqual(self.client.post('/api/remote-access/invite',json={},headers=self.origin_headers()).status_code,400)
            response=self.client.post('/api/remote-access/invite',json={'confirmation':'Pair'},headers=self.origin_headers())
            self.assertEqual(response.status_code,200);value=response.get_json()
            self.assertTrue(value['url'].startswith('https://steve.example.ts.net/?pair='))
            self.assertTrue(db.validate_pairing_token(self.db_path,value['url'].split('=')[1]))
            self.assertTrue(value['qr'].startswith('data:image/png;base64,'))

    def test_native_status_is_local_only_and_excludes_proxy_requests(self):
        with patch('steve5150.app.frame_status_snapshot',return_value={'photos':3}) as snapshot:
            response=self.client.get('/internal/frame-status',environ_overrides={'REMOTE_ADDR':'127.0.0.1'})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.get_json(),{'photos':3})
            for address,headers in [('192.0.2.1',{}),('127.0.0.1',{'X-Forwarded-For':'192.0.2.1'})]:
                self.assertEqual(self.client.get('/internal/frame-status',headers=headers,
                    environ_overrides={'REMOTE_ADDR':address}).status_code,403)
            self.assertEqual(snapshot.call_count,1)

    def test_security_headers_protect_pairing_and_session_pages(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        self.assertIn("usb=()", response.headers["Permissions-Policy"])

    def test_home_page_contains_no_pairing_secret(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Steve Settings Management Panel", body)
        self.assertNotIn("pairingToken", body)

    def test_upload_requires_authenticated_session(self):
        response = self.client.post(
            "/api/upload",
            headers=self.origin_headers(),
            data={"files": (io.BytesIO(PNG), "photo.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 401)
        self.assertFalse((self.assets / "photo.png").exists())

    def test_mutating_endpoint_rejects_wrong_origin(self):
        self.authenticate_test_client()
        response = self.client.post(
            "/api/upload",
            headers={"Origin": "https://evil.example"},
            data={"files": (io.BytesIO(PNG), "photo.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 403)

    def test_authenticated_png_upload_is_optimized_and_audited(self):
        credential_id = self.authenticate_test_client()
        response = self.client.post(
            "/api/upload",
            headers=self.origin_headers(),
            data={"files": (io.BytesIO(PNG), "photo.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()
        self.assertEqual(payload["uploaded"], 1)
        stored = self.assets / payload["results"][0]["storedName"]
        self.assertEqual(stored.name, "photo.jpg")
        self.assertFalse((self.assets / "photo.png").exists())
        with Image.open(stored) as image:
            self.assertEqual(image.size, (1024, 600))
            self.assertEqual(image.format, "JPEG")
            self.assertLess(sum(image.getpixel((0, 300))), 20)
            self.assertGreater(sum(image.getpixel((512, 300))), 100)
        self.assertEqual(list(self.staging.iterdir()), [])

        with db.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM audit WHERE event='upload' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(row["credential_id"], credential_id)
        self.assertEqual(row["result"], "success")
        self.assertEqual(row["stored_filename"], "photo.jpg")
        self.assertEqual(row["bytes"], stored.stat().st_size)

    def test_filename_traversal_is_reduced_to_basename(self):
        self.authenticate_test_client()
        response = self.client.post(
            "/api/upload",
            headers=self.origin_headers(),
            data={"files": (io.BytesIO(PNG), "../../office-prank.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue((self.assets / "office-prank.jpg").exists())
        self.assertFalse((Path(self.tmp.name) / "office-prank.png").exists())

    def test_upload_publishes_atomically_across_service_bind_mounts(self):
        self.authenticate_test_client()
        self.assets.mkdir(parents=True, exist_ok=True)
        (self.assets / "photo.jpg").write_bytes(b"existing photo")
        real_link = os.link

        def separate_mounts(source, destination, *, follow_symlinks):
            self.assertFalse(follow_symlinks)
            source_path = Path(source)
            destination_path = Path(destination)
            if source_path.parent == self.staging and destination_path.parent == self.assets:
                raise OSError(errno.EXDEV, "Invalid cross-device link")
            return real_link(source, destination, follow_symlinks=follow_symlinks)

        with patch("steve5150.uploads.os.link", side_effect=separate_mounts):
            response = self.client.post("/api/upload", headers=self.origin_headers(),
                data={"files": (io.BytesIO(PNG), "photo.png")}, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        name = response.get_json()["results"][0]["storedName"]
        with Image.open(self.assets / name) as image:
            self.assertEqual(image.size, (1024, 600))
        self.assertEqual((self.assets / "photo.jpg").read_bytes(), b"existing photo")
        self.assertFalse(list(self.assets.glob("*.part")))
        self.assertFalse(list(self.staging.iterdir()))

    def test_failed_destination_copy_leaves_no_partial_photo(self):
        self.authenticate_test_client()
        def incomplete_copy(source, target, **kwargs):
            target.write(b"partial")
            raise OSError(errno.ENOSPC, "No space left on device")
        with patch("steve5150.uploads.os.link", side_effect=OSError(errno.EXDEV, "mount boundary")), \
             patch("steve5150.uploads.shutil.copyfileobj", side_effect=incomplete_copy):
            response = self.client.post("/api/upload", headers=self.origin_headers(),
                data={"files": (io.BytesIO(PNG), "photo.png")}, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(list(self.assets.iterdir()))
        self.assertFalse(list(self.staging.iterdir()))

    def test_other_publish_errors_do_not_attempt_destination_copy(self):
        self.authenticate_test_client()
        with patch("steve5150.uploads.os.link", side_effect=OSError(errno.EACCES, "Permission denied")), \
             patch("steve5150.uploads.shutil.copyfileobj") as copying:
            response = self.client.post("/api/upload", headers=self.origin_headers(),
                data={"files": (io.BytesIO(PNG), "photo.png")}, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 400)
        copying.assert_not_called()
        self.assertFalse(list(self.assets.iterdir()))
        self.assertFalse(list(self.staging.iterdir()))

    def test_content_must_match_extension(self):
        self.authenticate_test_client()
        response = self.client.post(
            "/api/upload",
            headers=self.origin_headers(),
            data={"files": (io.BytesIO(JPEG), "pretend.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse((self.assets / "pretend.png").exists())
        result = response.get_json()["results"][0]
        self.assertFalse(result["ok"])

    def test_final_claim_cannot_overwrite_a_competing_photo(self):
        self.authenticate_test_client()
        real_link = os.link
        existing = self.assets / "photo.jpg"
        claims = []

        def competing_publish(source, destination, *, follow_symlinks):
            self.assertFalse(follow_symlinks)
            claims.append(Path(destination))
            if len(claims) == 1:
                self.assertEqual(Path(destination), existing)
                # Another request finished between name selection and publication.
                with existing.open("xb") as other:
                    other.write(b"earlier photo")
            return real_link(source, destination, follow_symlinks=follow_symlinks)

        with patch("steve5150.uploads.os.link", side_effect=competing_publish):
            response = self.client.post("/api/upload", headers=self.origin_headers(),
                data={"files": (io.BytesIO(PNG), "photo.png")}, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(claims), 2)
        self.assertNotEqual(claims[0], claims[1])
        self.assertEqual(existing.read_bytes(), b"earlier photo")
        with Image.open(claims[1]) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.size, (1024, 600))
        self.assertEqual(set(self.assets.iterdir()), set(claims))
        self.assertFalse(list(self.staging.iterdir()))

    def test_collision_does_not_overwrite_existing_photo(self):
        self.authenticate_test_client()
        for payload in (PNG, PNG):
            response = self.client.post(
                "/api/upload",
                headers=self.origin_headers(),
                data={"files": (io.BytesIO(payload), "same.png")},
                content_type="multipart/form-data",
            )
            self.assertEqual(response.status_code, 200)
        files = sorted(self.assets.glob("same*.jpg"))
        self.assertEqual(len(files), 2)
        self.assertTrue((self.assets / "same.jpg").exists())
        self.assertTrue(any(path.name != "same.jpg" for path in files))
        for path in files:
            with Image.open(path) as image:
                self.assertEqual(image.size, (1024, 600))

    def test_pairing_token_is_short_lived_state_not_home_page_secret(self):
        token, expires = db.open_pairing(self.db_path, ttl_seconds=120)
        self.assertGreater(expires, db.now())
        response = self.client.get("/api/pairing/status", query_string={"token": token})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["pairing"])
        response = self.client.get("/api/pairing/status", query_string={"token": "wrong"})
        self.assertFalse(response.get_json()["pairing"])

    def test_registration_options_require_valid_pairing_token(self):
        response = self.client.post(
            "/api/register/options",
            headers=self.origin_headers(),
            json={"pairingToken": "wrong", "deviceName": "My phone"},
        )
        self.assertEqual(response.status_code, 403)

        token, _ = db.open_pairing(self.db_path, ttl_seconds=120)
        response = self.client.post(
            "/api/register/options",
            headers=self.origin_headers(),
            json={"pairingToken": token, "deviceName": "My phone"},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()
        self.assertIn("challenge", payload)
        self.assertIn("flowId", payload)
        self.assertEqual(payload["rp"]["id"], "steve.local")
        self.assertEqual(
            payload["authenticatorSelection"]["userVerification"], "required"
        )

    def test_caribou_registration_uses_new_origin_and_passkey_labels(self):
        origin = "https://caribou.local:5150"
        self.app.config.update(RP_ID="caribou.local", RP_NAME="Caribou",
                               OWNER_NAME="Caribou Owner", ORIGIN=origin)
        for device in ("iPhone", "Android"):
            with self.subTest(device=device):
                token, _ = db.open_pairing(self.db_path, ttl_seconds=120)
                request = {"pairingToken": token, "deviceName": device}
                old = self.client.post("/api/register/options", json=request,
                                       headers={"Origin": "https://steveos.local:5150"})
                self.assertEqual(old.status_code, 403)
                current = self.client.post("/api/register/options", json=request, headers={"Origin": origin})
                self.assertEqual(current.status_code, 200)
                options = current.get_json()
                self.assertEqual(options["rp"], {"id": "caribou.local", "name": "Caribou"})
                self.assertEqual(options["user"]["name"], "Caribou Owner")
                self.assertEqual(options["user"]["displayName"], "Caribou Owner")
                db.consume_pairing_token(self.db_path, token)
                used = self.client.post("/api/register/options", json=request, headers={"Origin": origin})
                self.assertEqual(used.status_code, 403)

    def test_native_frame_settings_are_keyed_and_confined_to_loopback(self):
        self.app.config["NATIVE_SETTINGS"] = True
        Path(self.app.config["FRAMEOS_FRAME_JSON"]).write_text(
            json.dumps({"frameAccessKey": "synthetic-frame-settings-key"}), encoding="utf-8")
        native = "http://127.0.0.1:5151"
        credential = {"X-Caribou-Frame-Key": "synthetic-frame-settings-key"}
        for base, headers in (
            (self.origin, credential),
            (native, {**credential, "X-Forwarded-For": "192.0.2.1"}),
            (native, {**credential, "Origin": self.origin}),
            (native, {**credential, "Sec-Fetch-Site": "same-origin"}),
            (native, {"X-Caribou-Frame-Key": "wrong-key"}),
        ):
            self.assertEqual(self.client.get("/api/weather", base_url=base, headers=headers).status_code, 404)
        self.assertEqual(self.client.get("/api/photos", base_url=native, headers=credential).status_code, 401)
        self.assertEqual(self.client.get("/api/display-schedule", base_url=native, headers=credential).status_code, 200)
        self.assertEqual(self.client.get("/api/weather", base_url=native, headers=credential).get_json()["clock"]["style"], "digital")
        with patch("steve5150.app.refresh_widgets_if_active"):
            response = self.client.post("/api/weather", base_url=native, headers=credential,
                                        json={"clockStyle": "analog", "clockEnabled": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["clock"]["style"], "analog")
        self.authenticate_test_client()
        self.assertEqual(self.client.get("/api/weather").get_json()["clock"]["style"], "analog")
        self.app.config["NATIVE_SETTINGS"] = False
        self.assertEqual(self.client.get("/api/weather", base_url=native, headers=credential).status_code, 404)

    def test_frame_time_zone_has_shared_authenticated_web_and_native_controls(self):
        marker = Path(self.tmp.name) / "frame-time-zone"
        self.app.config.update(NATIVE_SETTINGS=True, CLOCK_LOCALTIME="/unused/localtime", FRAME_TIME_ZONE_CONTROL=marker)
        marker.touch()
        key = "frame-time-zone-fixture"
        Path(self.app.config["FRAMEOS_FRAME_JSON"]).write_text(
            json.dumps({"frameAccessKey": key}), encoding="utf-8")
        route = "/api/time-zone"
        weather_before = self.client.get("/api/weather")
        self.assertEqual(weather_before.status_code, 401)
        self.assertEqual(self.client.post(route, json={"timeZone": "UTC"}, headers=self.origin_headers()).status_code, 401)
        self.authenticate_test_client()
        self.assertEqual(self.client.post(route, json={"timeZone": "UTC"}, headers={"Origin": "https://example.net"}).status_code, 403)
        self.assertEqual(self.client.post(route, json={"timeZone": "../UTC"}, headers=self.origin_headers()).status_code, 400)
        self.assertIn("America/Denver", self.client.get(route).get_json()["timeZones"])

        native = {"base_url": "http://127.0.0.1:5151", "headers": {"X-Caribou-Frame-Key": key}}
        self.assertEqual(self.client.get(route, **native).status_code, 200)
        self.assertEqual(self.client.get(route, headers=native["headers"], base_url=self.origin).status_code, 404)
        with (patch("steve5150.app.HTTPConnection") as transport,
              patch("steve5150.app.refresh_widgets_if_active")):
            broker = transport.return_value
            broker.getresponse.return_value.__enter__.return_value.status = 204
            for requested, connection in (("America/Denver", {"headers": self.origin_headers()}), ("Pacific/Honolulu", native)):
                edited = self.client.post(route, json={"timeZone": requested}, **connection)
                self.assertEqual(edited.status_code, 200, edited.get_json())
                self.assertEqual(edited.get_json()["timeZone"], requested)
                method, path = broker.request.call_args.args
                self.assertEqual(method, "POST")
                self.assertEqual(path, "/settings-time-zone?zone=" + requested.replace("/", "%2F"))
                self.assertEqual(broker.request.call_args.kwargs["headers"]["X-Caribou-Frame-Key"], key)
            self.assertEqual(broker.close.call_count, 2)

    def native_control_headers(self):
        self.app.config["NATIVE_CONTROLS"] = True
        Path(self.app.config["FRAMEOS_FRAME_JSON"]).write_text(
            '{"frameAccessKey":"local-control-test"}', encoding="utf-8"
        )
        return {"base_url": "http://127.0.0.1:5151",
                "headers": {"X-Caribou-Frame-Key": "local-control-test"}}

    def test_home_access_mode_is_local_password_protected_and_immediately_revocable(self):
        native = self.native_control_headers()
        self.app.config["HOME_ACCESS_MODE"] = True
        internal = "/internal/touch/access-mode"
        route = "/api/access-mode"
        lan = {"X-Forwarded-For": "192.168.1.5", "X-Forwarded-Proto": "https", "Origin": self.origin}
        browser = {"base_url": self.origin, "headers": lan}
        password = "Fixture password"
        self.assertEqual(self.client.get(route, **browser).status_code, 401)
        self.assertEqual(self.client.get(internal, **native).get_json(), {"configured": False, "home": False})
        payload = {"home": True, "password": password, "confirm": password}
        self.assertEqual(self.client.post(internal, json={**payload, "confirm": ""}, **native).status_code, 403)
        response = self.client.post(internal, json=payload, **native)
        self.assertEqual(response.get_json(), {"configured": True, "home": True})
        self.assertNotIn(password, self.db_path.read_bytes().decode(errors="ignore"))
        self.assertTrue(self.client.get("/api/me", **browser).get_json()["homeNetwork"])
        self.assertEqual(self.client.post("/api/upload", **browser,
                                         data={"files": (io.BytesIO(PNG), "home.png")}).status_code, 200)
        self.assertEqual(self.client.get("/api/remote-access", **browser).status_code, 403)
        self.assertFalse(self.client.get("/api/me", base_url=self.origin).get_json()["authenticated"])
        for address in ("100.64.10.5", "203.0.113.5"):
            headers = {**lan, "X-Forwarded-For": address}
            self.assertFalse(self.client.get("/api/me", base_url=self.origin,
                                             headers=headers).get_json()["authenticated"])
        self.app.config["REMOTE_PANEL"] = True
        self.assertFalse(self.client.get("/api/me", **browser).get_json()["authenticated"])
        self.app.config["REMOTE_PANEL"] = False

        # Existing passkey owners can still enroll another device and operate the switch.
        for _ in range(5):
            self.assertEqual(self.client.post(route, json={"home": False, "password": "wrong password"},
                                              **browser).status_code, 403)
        self.assertEqual(self.client.post(route, json={"home": False, "password": password}, **browser).status_code, 429)
        with patch.object(db, "now", return_value=db.now() + 31):
            response = self.client.post(route, json={"home": False, "password": password}, **browser)
        self.assertEqual(response.get_json(), {"configured": True, "home": False})
        self.assertFalse(self.client.get("/api/me", **browser).get_json()["authenticated"])

    def test_native_calendar_is_keyed_and_confined_to_loopback(self):
        native = self.native_control_headers()
        route = "/internal/touch/calendar"
        payload = {"provider": "outlook", "url": "https://outlook.office.com/owa/calendar/example/calendar.ics"}
        self.assertEqual(self.client.post(route, json=payload, **native).status_code, 404)
        self.app.config["CARIBOU_INTEGRATIONS"] = True
        for access in (
            {"base_url": native["base_url"]},
            {**native, "base_url": self.origin},
            {**native, "environ_overrides": {"REMOTE_ADDR": "192.0.2.10"}},
            {**native, "headers": {"X-Caribou-Frame-Key": "wrong"}},
            {**native, "headers": {**native["headers"], "Origin": self.origin}},
            {**native, "headers": {**native["headers"], "X-Forwarded-Proto": "https"}},
        ):
            with self.subTest(access=access):
                self.assertEqual(self.client.post(route, json=payload, **access).status_code, 404)
        self.assertFalse(self.db_path.with_name("calendar.json").exists())

    def test_native_calendar_saves_valid_links_without_returning_them(self):
        from steve5150 import calendar_connections

        native = self.native_control_headers()
        self.app.config["CARIBOU_INTEGRATIONS"] = True
        path = self.db_path.with_name("calendar.json")
        route = "/internal/touch/calendar"
        url = "https://calendar.google.com/calendar/ical/example/private-fixture/basic.ics"
        payload = {"provider": "google", "url": url}
        for invalid in ({**payload, "url": None}, {**payload, "provider": "file"},
                        {**payload, "url": "https://example.net/private-fixture.ics"},
                        {**payload, "action": "voice-create"}):
            with self.subTest(invalid=invalid):
                response = self.client.post(route, json=invalid, **native)
                self.assertEqual(response.status_code, 400)
                self.assertNotIn(b"private-fixture", response.data)
        self.assertFalse(path.exists())

        # Exercise the real link validation and publication. Only the Linux file lock
        # is replaced here so the native route regression also runs on Windows.
        from contextlib import nullcontext
        with patch.object(calendar_connections, "transaction", return_value=nullcontext({"file": {"status": "ready"}})):
            response = self.client.post(route, json=payload, **native)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"ok": True})
        connections = calendar_connections.snapshot(path)["connections"]
        self.assertEqual(connections["google"]["url"], url)
        self.assertEqual(connections["file"]["status"], "ready")
        self.assertNotIn(b"private-fixture", response.data)
        self.assertFalse(self.db_path.with_name("voice-key.json").exists())

    def test_native_photo_controls_remain_local_and_keep_the_last_photo(self):
        native = self.native_control_headers()
        self.assets.mkdir(exist_ok=True)
        for name in ("pic-b.jpg", "pic-a.jpg"):
            (self.assets / name).write_bytes(JPEG)
        listed = self.client.get("/internal/touch/photos?sort=name&page=80", **native).get_json()
        self.assertEqual((listed["page"], listed["total"]), (0, 2))
        self.assertEqual([photo["name"] for photo in listed["photos"]], ["pic-a.jpg", "pic-b.jpg"])
        proxied = {**native, "headers": {**native["headers"], "X-Forwarded-Proto": "https"}}
        self.assertEqual(self.client.get("/internal/touch/photos", **proxied).status_code, 404)
        self.assertEqual(self.client.get("/api/photos", **native).status_code, 401)
        preview = self.client.get("/internal/touch/photo-preview?name=pic-a.jpg", **native).get_json()["preview"]
        self.assertTrue(preview.startswith("data:image/jpeg;base64,/9j/"))
        self.assertLessEqual(len(preview), 54700)
        payload = {"filename": "pic-a.jpg", "confirmName": "pic-a.jpg"}
        self.assertEqual(self.client.post("/api/photos/delete", json=payload, **proxied).status_code, 404)
        self.assertEqual(self.client.post("/api/photos/delete", json=payload, **native).status_code, 200)
        payload = {"filename": "pic-b.jpg", "confirmName": "pic-b.jpg"}
        self.assertEqual(self.client.post("/api/photos/delete", json=payload, **native).status_code, 409)
        self.assertTrue((self.assets / "pic-b.jpg").is_file())
        self.app.config["NATIVE_CONTROLS"] = False
        self.assertEqual(self.client.get("/internal/touch/photos", **native).status_code, 404)

    def test_native_remote_qr_and_restart_action_authorization(self):
        native = self.native_control_headers()
        with patch("steve5150.app.tailscale_control.status", return_value={
            "state": "signing-in", "loginUrl": "https://login.tailscale.com/a/synthetic-token",
        }):
            data = self.client.get("/api/remote-access", **native).get_json()
            self.assertTrue(data["localOwner"])
            self.assertTrue(data["remoteAccess"]["loginQr"].startswith("data:image/png;base64,"))
            self.assertNotIn("loginUrl", data["remoteAccess"])
        with patch("steve5150.app.system_control.capabilities",
                   return_value={"ready": True, "actions": ["restart-frameos", "reboot"]}), \
             patch("steve5150.app.system_control.request_action", return_value={"ok": True}) as action:
            self.assertEqual(self.client.post("/api/system-control", json={
                "action": "reboot", "confirmation": "Reboot",
            }, **native).status_code, 400)
            self.assertEqual(self.client.post("/api/system-control", json={
                "action": "restart-frameos", "confirmation": "Restart",
            }, **native).status_code, 200)
            action.assert_called_once_with("restart-frameos")

    def test_native_support_export_uses_the_redacted_bundle_generator(self):
        native = self.native_control_headers()
        with patch("steve5150.app.support.remote_status", return_value={}), \
             patch("steve5150.app.support.diagnostics", return_value={}), \
             patch("steve5150.app.support_bundle.build", return_value={"format": "support-test"}) as build:
            response = self.client.post("/internal/touch/support-export", json={}, **native)
            self.assertEqual(response.status_code, 200)
            filename = response.get_json()["filename"]
            saved = self.db_path.parent / "support-exports" / filename
            self.assertEqual(json.loads(saved.read_bytes()), {"format": "support-test"})
            build.assert_called_once()
            self.assertEqual(self.client.post("/internal/touch/support-export", json={}).status_code, 404)

    def test_native_slideshow_is_one_queued_request(self):
        self.app.config["NATIVE_SETTINGS"] = True
        frame = self.app.config["FRAMEOS_FRAME_JSON"]
        Path(frame).write_text(json.dumps({"frameAccessKey": "fixture"}), encoding="utf-8")
        with patch("steve5150.frameos_control.set_slideshow_preferences",
                   return_value={"slideshowInterval": 900, "imageOrder": "alphabetical"}) as update:
            response = self.client.post("/api/slideshow/preferences", base_url="http://127.0.0.1:5151",
                                        headers={"X-Caribou-Frame-Key": "fixture"},
                                        json={"intervalSeconds": 900, "imageOrder": "alphabetical"})
        self.assertEqual(response.status_code, 202)
        update.assert_called_once_with(frame, 900, "alphabetical", base_url=self.app.config["FRAMEOS_BASE_URL"], wait=False)

    def test_overlapping_verified_registrations_create_one_authorized_passkey(self):
        from threading import Barrier
        from types import SimpleNamespace
        token,_=db.open_pairing(self.db_path,ttl_seconds=120)
        flows=[self.client.post('/api/register/options',headers=self.origin_headers(),
            json={'pairingToken':token,'deviceName':'Synthetic'}).get_json()['flowId'] for _ in range(2)]
        barrier=Barrier(2)
        def verified(**kwargs):
            barrier.wait(timeout=5)
            return SimpleNamespace(credential_id=kwargs['credential']['id'].encode(),
                credential_public_key=b'synthetic-key',sign_count=0,aaguid=None,credential_backed_up=False)
        def attempt(i):
            with self.app.test_client() as client:
                return client.post('/api/register/verify',headers=self.origin_headers(),json={
                    'pairingToken':token,'flowId':flows[i],'deviceName':'Synthetic',
                    'credential':{'id':'synthetic-'+str(i),'response':{}}}).status_code
        with patch('steve5150.app.verify_registration_response',side_effect=verified), ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(attempt,range(2))),[200,403])
        self.assertEqual(len(db.active_credentials(self.db_path)),1)
        self.assertFalse(db.validate_pairing_token(self.db_path,token))

    def test_authentication_options_refuse_when_no_devices_are_enrolled(self):
        response = self.client.post(
            "/api/auth/options",
            headers=self.origin_headers(),
            json={},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()["error"], "no_enrolled_devices")

    def test_authentication_options_do_not_expose_registered_credential_ids(self):
        credential_id = self.authenticate_test_client()
        response = self.client.post(
            "/api/auth/options",
            headers=self.origin_headers(),
            json={},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertNotIn(credential_id, json.dumps(payload))
        self.assertEqual(payload["userVerification"], "required")

    def test_me_reports_authenticated_device(self):
        self.authenticate_test_client("My phone")
        response = self.client.get("/api/me")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["authenticated"])
        self.assertEqual(payload["deviceName"], "My phone")


    def test_home_page_contains_native_time_inputs(self):
        response = self.client.get("/")
        body = response.get_data(as_text=True)
        self.assertIn('id="scheduleCard"', body)
        self.assertIn('id="wakeTime" type="time"', body)
        self.assertIn('id="sleepTime" type="time"', body)
        self.assertIn('id="scheduleEnabled" type="checkbox"', body)

    def test_ssmp_home_contains_slideshow_and_status_controls(self):
        response = self.client.get("/")
        body = response.get_data(as_text=True)
        self.assertIn('id="managePhotosCard"', body)
        self.assertIn('id="slideshowCard"', body)
        self.assertIn('id="slideshowInterval"', body)
        self.assertIn('id="saveSlideshowButton"', body)
        self.assertIn('id="statusCard"', body)
        self.assertIn('id="refreshStatusButton"', body)
        self.assertIn("Restart FrameOS, Reboot, and Shut Down", body)
        self.assertNotIn('id="rebootButton"', body)
        self.assertNotIn('id="shutdownButton"', body)

    def test_slideshow_requires_authentication(self):
        response = self.client.get("/api/slideshow")
        self.assertEqual(response.status_code, 401)
        response = self.client.post(
            "/api/slideshow",
            headers=self.origin_headers(),
            json={"intervalSeconds": 30},
        )
        self.assertEqual(response.status_code, 401)

    def test_slideshow_update_validates_and_audits(self):
        credential_id = self.authenticate_test_client()
        with patch(
            "steve5150.app.get_frameos_status",
            return_value={
                "sceneId": "slide",
                "sceneName": "Slideshow",
                "slideshowInterval": 300,
                "fadeEnabled": False,
            },
        ):
            response = self.client.get("/api/slideshow")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["intervalSeconds"], 300)

        response = self.client.post(
            "/api/slideshow",
            headers=self.origin_headers(),
            json={"intervalSeconds": 17},
        )
        self.assertEqual(response.status_code, 400)

        with patch(
            "steve5150.app.set_slideshow_interval",
            return_value={
                "sceneId": "slide",
                "sceneName": "Slideshow",
                "slideshowInterval": 30,
                "fadeEnabled": False,
            },
        ) as setter:
            response = self.client.post(
                "/api/slideshow",
                headers=self.origin_headers(),
                json={"intervalSeconds": 30},
            )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.get_json()["intervalSeconds"], 30)
        setter.assert_called_once()

        with db.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM audit WHERE event='slideshow_interval_updated' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(row["credential_id"], credential_id)
        self.assertEqual(row["result"], "success")
        self.assertEqual(row["detail"], "30")

    def test_slideshow_update_rejects_wrong_origin(self):
        self.authenticate_test_client()
        response = self.client.post(
            "/api/slideshow",
            headers={"Origin": "https://evil.example"},
            json={"intervalSeconds": 30},
        )
        self.assertEqual(response.status_code, 403)

    def test_slideshow_rejects_malformed_payloads_without_controlling_frame(self):
        self.authenticate_test_client()
        payloads = [[], [30], "30", None, {}, {"intervalSeconds": 30.9},
                    {"intervalSeconds": True}, {"intervalSeconds": "30"},
                    {"intervalSeconds": 30.0}, {"intervalSeconds": float("inf")}]
        with patch("steve5150.app.set_slideshow_interval") as setter:
            for payload in payloads:
                with self.subTest(payload=payload):
                    response = self.client.post(
                        "/api/slideshow", headers=self.origin_headers(),
                        data=json.dumps(payload), content_type="application/json",
                    )
                    self.assertEqual(response.status_code, 400)
            setter.assert_not_called()

    def test_schedule_malformed_json_does_not_reset_saved_settings(self):
        self.authenticate_test_client()
        self.client.post("/api/display-schedule", headers=self.origin_headers(),
                         json={"enabled": False, "wakeTime": "06:45", "sleepTime": "20:15"})
        before = self.schedule_file.read_bytes()
        for payload in ["{", "null", "[]"]:
            response = self.client.post(
                "/api/display-schedule", headers=self.origin_headers(),
                data=payload, content_type="application/json",
            )
            self.assertEqual(response.status_code, 400)
            self.assertEqual(self.schedule_file.read_bytes(), before)

    def test_status_returns_photo_and_frame_health(self):
        self.authenticate_test_client()
        self.assets.mkdir(parents=True, exist_ok=True)
        (self.assets / "one.jpg").write_bytes(b"a" * 100)
        (self.assets / "two.jpg").write_bytes(b"b" * 200)
        (self.assets / ".hidden.jpg").write_bytes(b"x" * 500)

        with patch(
            "steve5150.app.get_frameos_status",
            return_value={
                "sceneId": "slide",
                "sceneName": "Slideshow",
                "slideshowInterval": 300,
                "fadeEnabled": False,
            },
        ):
            response = self.client.get("/api/status")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["photos"]["count"], 2)
        self.assertEqual(payload["photos"]["bytes"], 300)
        self.assertTrue(payload["frameos"]["available"])
        self.assertEqual(payload["frameos"]["sceneName"], "Slideshow")
        self.assertIn(300, payload["allowedIntervals"])
        self.assertGreater(payload["storage"]["freeBytes"], 0)

    def test_photo_management_requires_authentication(self):
        response = self.client.get("/api/photos")
        self.assertEqual(response.status_code, 401)
        response = self.client.get("/api/photos/view", query_string={"name": "photo.jpg"})
        self.assertEqual(response.status_code, 401)
        response = self.client.post(
            "/api/photos/delete",
            headers=self.origin_headers(),
            json={"filename": "photo.jpg", "confirmName": "photo.jpg"},
        )
        self.assertEqual(response.status_code, 401)

    def test_photo_list_and_view_ignore_hidden_and_nested_files(self):
        self.authenticate_test_client()
        self.assets.mkdir(parents=True, exist_ok=True)
        (self.assets / "one.jpg").write_bytes(JPEG)
        (self.assets / "two.jpg").write_bytes(JPEG)
        (self.assets / ".hidden.jpg").write_bytes(JPEG)
        nested = self.assets / "album"
        nested.mkdir()
        (nested / "three.jpg").write_bytes(JPEG)

        response = self.client.get("/api/photos")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["count"], 2)
        self.assertEqual({row["name"] for row in payload["photos"]}, {"one.jpg", "two.jpg"})

        response = self.client.get("/api/photos/view", query_string={"name": "one.jpg"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, JPEG)
        self.assertTrue(response.content_type.startswith("image/jpeg"))
        response.close()

        response = self.client.get("/api/photos/view", query_string={"name": "../one.jpg"})
        self.assertEqual(response.status_code, 404)

    def test_photo_delete_requires_exact_confirmation_and_origin(self):
        self.authenticate_test_client()
        self.assets.mkdir(parents=True, exist_ok=True)
        (self.assets / "one.jpg").write_bytes(JPEG)
        (self.assets / "two.jpg").write_bytes(JPEG)

        response = self.client.post(
            "/api/photos/delete",
            headers={"Origin": "https://evil.example"},
            json={"filename": "one.jpg", "confirmName": "one.jpg"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertTrue((self.assets / "one.jpg").exists())

        response = self.client.post(
            "/api/photos/delete",
            headers=self.origin_headers(),
            json={"filename": "one.jpg", "confirmName": "different.jpg"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue((self.assets / "one.jpg").exists())

    def test_concurrent_deletes_preserve_the_final_photo(self):
        self.authenticate_test_client()
        self.assets.mkdir(parents=True, exist_ok=True)
        (self.assets / "one.jpg").write_bytes(JPEG)
        (self.assets / "two.jpg").write_bytes(JPEG)
        cookie = self.client.get_cookie(SESSION_COOKIE)
        entered, release = Event(), Event()
        original_unlink = Path.unlink

        def paused_unlink(path, *args, **kwargs):
            if path == self.assets / "one.jpg":
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("test deletion was not released")
            return original_unlink(path, *args, **kwargs)

        def delete(name):
            client = self.app.test_client()
            client.set_cookie(SESSION_COOKIE, cookie.value, secure=True)
            return client.post("/api/photos/delete", headers=self.origin_headers(),
                               json={"filename": name, "confirmName": name}).status_code

        with patch("steve5150.app.refresh_slideshow_if_active", return_value={"sceneName": "Slideshow"}), patch(
            "pathlib.Path.unlink", paused_unlink
        ), ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(delete, "one.jpg")
            try:
                self.assertTrue(entered.wait(5))
                second = executor.submit(delete, "two.jpg")
                self.assertFalse(second.done())
            finally:
                release.set()
            self.assertEqual(first.result(timeout=5), 200)
            self.assertEqual(second.result(timeout=5), 409)
        self.assertEqual(list(self.assets.glob("*.jpg")), [self.assets / "two.jpg"])

    def test_photo_delete_keeps_last_photo(self):
        self.authenticate_test_client()
        self.assets.mkdir(parents=True, exist_ok=True)
        (self.assets / "only.jpg").write_bytes(JPEG)
        response = self.client.post(
            "/api/photos/delete",
            headers=self.origin_headers(),
            json={"filename": "only.jpg", "confirmName": "only.jpg"},
        )
        self.assertEqual(response.status_code, 409)
        self.assertTrue((self.assets / "only.jpg").exists())

    def test_photo_delete_removes_display_copy_refreshes_slideshow_and_audits(self):
        credential_id = self.authenticate_test_client()
        self.assets.mkdir(parents=True, exist_ok=True)
        (self.assets / "one.jpg").write_bytes(JPEG)
        (self.assets / "two.jpg").write_bytes(JPEG)

        with patch(
            "steve5150.app.refresh_slideshow_if_active",
            return_value={"sceneName": "Slideshow"},
        ) as refresher:
            response = self.client.post(
                "/api/photos/delete",
                headers=self.origin_headers(),
                json={"filename": "one.jpg", "confirmName": "one.jpg"},
            )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["deleted"], "one.jpg")
        self.assertEqual(payload["count"], 1)
        self.assertFalse((self.assets / "one.jpg").exists())
        self.assertTrue((self.assets / "two.jpg").exists())
        refresher.assert_called_once()

        with db.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM audit WHERE event='photo_deleted' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(row["credential_id"], credential_id)
        self.assertEqual(row["result"], "success")
        self.assertEqual(row["original_filename"], "one.jpg")
        self.assertEqual(row["stored_filename"], "one.jpg")
        self.assertGreater(row["bytes"], 0)
        self.assertTrue(row["sha256"])

    def test_display_schedule_requires_authentication(self):
        response = self.client.get("/api/display-schedule")
        self.assertEqual(response.status_code, 401)
        response = self.client.post(
            "/api/display-schedule",
            headers=self.origin_headers(),
            json={"enabled": True, "wakeTime": "07:30", "sleepTime": "19:30", "timezone": "America/Chicago"},
        )
        self.assertEqual(response.status_code, 401)

    def test_display_schedule_defaults_and_persists(self):
        credential_id = self.authenticate_test_client()
        response = self.client.get("/api/display-schedule")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {"enabled": True, "wakeTime": "07:30", "sleepTime": "19:30", "timezone": "America/Chicago"},
        )

        response = self.client.post(
            "/api/display-schedule",
            headers=self.origin_headers(),
            json={"enabled": True, "wakeTime": "06:45", "sleepTime": "20:15", "timezone": "America/Chicago"},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["wakeTime"], "06:45")
        self.assertEqual(payload["sleepTime"], "20:15")

        saved = json.loads(self.schedule_file.read_text())
        self.assertEqual(
            saved,
            {"enabled": True, "wakeTime": "06:45", "sleepTime": "20:15", "timezone": "America/Chicago"},
        )

        with db.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM audit WHERE event='display_schedule_updated' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(row["credential_id"], credential_id)
        self.assertEqual(row["result"], "success")

    def test_display_schedule_rejects_invalid_time_and_wrong_origin(self):
        self.authenticate_test_client()

        response = self.client.post(
            "/api/display-schedule",
            headers={"Origin": "https://evil.example"},
            json={"enabled": True, "wakeTime": "07:30", "sleepTime": "19:30", "timezone": "America/Chicago"},
        )
        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            "/api/display-schedule",
            headers=self.origin_headers(),
            json={"enabled": True, "wakeTime": "25:00", "sleepTime": "19:30"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.schedule_file.exists())


    def test_home_page_contains_weather_controls(self):
        response = self.client.get("/")
        body = response.get_data(as_text=True)
        self.assertIn('id="weatherCard"', body)
        self.assertIn('id="weatherEnabled"', body)
        self.assertIn('id="hourlyForecastEnabled"', body)
        self.assertIn('id="weatherCorner"', body)
        self.assertIn('id="refreshWeatherButton"', body)

    def test_weather_settings_require_auth_and_validate_corner(self):
        response = self.client.get("/api/weather")
        self.assertEqual(response.status_code, 401)

        self.authenticate_test_client()
        response = self.client.get("/api/weather")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["enabled"], False)
        self.assertEqual(response.get_json()["corner"], "lower-right")

        response = self.client.post(
            "/api/weather",
            headers=self.origin_headers(),
            json={"enabled": True, "corner": "upper-left"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["enabled"])
        self.assertEqual(response.get_json()["corner"], "upper-left")

        response = self.client.post(
            "/api/weather",
            headers=self.origin_headers(),
            json={"enabled": True, "corner": "middle"},
        )
        self.assertEqual(response.status_code, 400)

    def test_hourly_forecast_shared_with_slideshow_and_preserved_on_partial_saves(self):
        self.authenticate_test_client()
        self.weather_settings_file.write_text('{"enabled":true,"clockEnabled":true}', encoding="utf-8")

        def check_readers(expected):
            for endpoint in ("/api/weather", "/internal/weather"):
                data = self.client.get(endpoint).get_json()
                self.assertIs(data["hourlyForecastEnabled"], expected)
                self.assertTrue(data["enabled"])
                self.assertTrue(data["clock"]["enabled"])

        def save(**settings):
            return self.client.post("/api/weather", headers=self.origin_headers(), json=settings)

        check_readers(True)
        with patch("steve5150.app.refresh_widgets_if_active"):
            self.assertEqual(save(hourlyForecastEnabled=False).status_code, 200)
            check_readers(False)
            self.assertEqual(save(units="celsius").status_code, 200)
            for bad in ("false", None, 0, 1):
                self.assertEqual(save(hourlyForecastEnabled=bad).status_code, 400)
            check_readers(False)
            self.assertEqual(save(hourlyForecastEnabled=True).status_code, 200)
            check_readers(True)
        saved = json.loads(self.weather_settings_file.read_bytes())
        self.assertTrue(saved["hourlyForecastEnabled"])
        self.assertEqual(saved["units"], "celsius")

    def test_weather_refresh_is_authenticated_and_audited(self):
        credential_id = self.authenticate_test_client()
        sample = {
            "location": "Chicago, IL 60601",
            "station": "KORD",
            "temperatureF": 57,
            "description": "Clear",
            "condition": "clear",
            "observationTime": "2026-10-08T05:30:00+00:00",
            "fetchedAt": "2026-10-08T05:54:00+00:00",
        }
        with patch("steve5150.app.refresh_weather", return_value=sample):
            response = self.client.post(
                "/api/weather/refresh",
                headers=self.origin_headers(),
                json={},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["weather"]["temperatureF"], 57)
        with db.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM audit WHERE event='weather_refresh' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(row["credential_id"], credential_id)
        self.assertEqual(row["result"], "success")

    def test_internal_weather_is_direct_loopback_only(self):
        self.weather_settings_file.write_text(
            json.dumps({"enabled": True, "corner": "upper-right"})
        )
        self.weather_cache_file.write_text(
            json.dumps({"temperatureF": 57, "description": "Clear", "condition": "clear"})
        )
        response = self.client.get("/internal/weather")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["enabled"])
        self.assertEqual(payload["corner"], "upper-right")
        self.assertEqual(payload["weather"]["temperatureF"], 57)

        response = self.client.get(
            "/internal/weather",
            headers={"X-Forwarded-For": "192.168.1.50"},
        )
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
