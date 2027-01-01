from __future__ import annotations

from base64 import b64encode
import hashlib
from io import BytesIO
from ipaddress import IPv6Address, ip_address, ip_network
from hmac import compare_digest
from http.client import HTTPConnection, HTTPException
import json
import os
import runpy
import sqlite3
import shutil
from tempfile import NamedTemporaryFile
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo, available_timezones

from flask import Flask, jsonify, make_response, redirect, render_template, request, send_file
from werkzeug.exceptions import RequestEntityTooLarge
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from . import db as state
from . import display_control
from . import system_control
from . import support
from . import support_bundle
from . import support_control
from . import startup_splash
from . import tailscale_control
from .diagnostics import network_addresses
from .storage_status import storage_status
from .backup_panel import status as backup_panel_status
from .backup_status import backup_status
from .frame_status import snapshot as frame_status_snapshot
from .uploads import UploadRejected, store_upload
from dataclasses import asdict, replace
from .weather import search_locations, resolve_location
from .display_schedule import as_api, load_schedule, save_schedule, schedule_from_json
from .frameos_control import (
    ALLOWED_INTERVALS,
    ALLOWED_ORDERS,
    set_slideshow_order,
    FrameOSControlError,
    get_frameos_status,
    refresh_slideshow_if_active,
    refresh_widgets_if_active,
    set_slideshow_interval,
    _access_key,
)
from .weather import (
    api_payload as weather_api_payload,
    load_cache as load_weather_cache,
    load_settings as load_weather_settings,
    parse_settings as parse_weather_settings,
    refresh_weather,
    save_settings as save_weather_settings,
)


SESSION_COOKIE = "steve5150_session"
HOME_ADDRESS_RANGES = tuple(map(ip_network, (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7", "fe80::/10",
)))


UPDATE_INSTALLING = Path("/run/caribou-updates/installing")
POWER_ACTIONS = {"reboot", "shutdown"}


def _power_paused() -> bool:
    """Keep power on while packages are being installed, even for a stale browser."""
    try:
        UPDATE_INSTALLING.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _security_updates_status() -> dict[str, Any] | None:
    """Expose only the updater's public snapshot. Never run an update from CSMP."""
    client = Path("/usr/local/libexec/caribou-updates/client.py")
    try:
        if not system_control.trusted_file(client):
            return None
        data = runpy.run_path(str(client))["status"]()
    except Exception:
        # A missing or broken updater must not hide the rest of Status. Never
        # pass exception details or package-manager output to the browser.
        return None
    if not isinstance(data, dict):
        return None
    text_fields = {"state": 24, "message": 512, "lastCheck": 64, "nextRun": 64}
    for key, limit in text_fields.items():
        value = data.get(key)
        if not isinstance(value, str) or len(value) > limit or not value.isprintable():
            return None
    if (type(data.get("available")) is not int or data["available"] < 0
            or type(data.get("attention")) is not bool or type(data.get("rebootRequired")) is not bool):
        return None
    return {key: data[key] for key in (*text_fields, "available", "attention", "rebootRequired")}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return default if raw is None else int(raw)


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.update(
        STARTUP_SPLASH_FILE=os.environ.get("STEVE5150_STARTUP_SPLASH_FILE", "/srv/frameos/state/steve5150/app/startup_splash.json"),
        BACKUP_DIR=os.environ.get("STEVE5150_BACKUP_DIR", "/srv/frameos/steve5150/backups"),
        DATABASE=os.environ.get("STEVE5150_DB", "/srv/frameos/state/steve5150/steve5150.sqlite3"),
        ASSETS_DIR=os.environ.get("STEVE5150_ASSETS", "/srv/assets"),
        STAGING_DIR=os.environ.get("STEVE5150_STAGING", "/srv/frameos/state/steve5150/staging"),
        RP_ID=os.environ.get("STEVE5150_RP_ID", "steve.local"),
        RP_NAME=os.environ.get("STEVE5150_RP_NAME", "SonicPad Steve"),
        OWNER_NAME=os.environ.get("STEVE5150_OWNER_NAME", "Steve Owner"),
        ORIGIN=os.environ.get("STEVE5150_ORIGIN", "https://steve.local:5150"),
        NATIVE_SETTINGS=os.environ.get("STEVE5150_NATIVE_SETTINGS") == "1",
        NATIVE_CONTROLS=os.environ.get("CARIBOU_NATIVE_CONTROLS") == "1",
        CARIBOU_INTEGRATIONS=os.environ.get("CARIBOU_INTEGRATIONS") == "1",
        HOME_ACCESS_MODE=os.environ.get("CARIBOU_HOME_ACCESS_MODE") == "1",
        REMOTE_PANEL=False,
        SESSION_TTL_SECONDS=_env_int("STEVE5150_SESSION_TTL_SECONDS", 15 * 60),
        FLOW_TTL_SECONDS=_env_int("STEVE5150_FLOW_TTL_SECONDS", 3 * 60),
        MAX_FILE_BYTES=_env_int("STEVE5150_MAX_FILE_BYTES", 50 * 1024 * 1024),
        MAX_BATCH_BYTES=_env_int("STEVE5150_MAX_BATCH_BYTES", 250 * 1024 * 1024),
        MIN_FREE_BYTES=_env_int("STEVE5150_MIN_FREE_BYTES", 512 * 1024 * 1024),
        DISPLAY_SCHEDULE_FILE=os.environ.get(
            "STEVE5150_DISPLAY_SCHEDULE_FILE",
            "/srv/frameos/state/steve5150/app/display_schedule.json",
        ),
        FRAMEOS_FRAME_JSON=os.environ.get(
            "STEVE5150_FRAMEOS_FRAME_JSON",
            "/srv/frameos/current/frame.json",
        ),
        DISPLAY_CONTROL_FILE=os.environ.get("STEVE5150_DISPLAY_CONTROL_FILE", "/srv/frameos/state/steve5150/app/display_control.json"),
        DISPLAY_CONTROL_STATUS=os.environ.get("STEVE5150_DISPLAY_CONTROL_STATUS", "/run/steve-display-control/status.json"),
        FRAMEOS_BASE_URL=os.environ.get(
            "STEVE5150_FRAMEOS_BASE_URL",
            "http://127.0.0.1:8787",
        ),
        WEATHER_SETTINGS_FILE=os.environ.get(
            "STEVE5150_WEATHER_SETTINGS_FILE",
            "/srv/frameos/state/steve5150/app/weather_settings.json",
        ),
        WEATHER_CACHE_FILE=os.environ.get(
            "STEVE5150_WEATHER_CACHE_FILE",
            "/srv/frameos/state/steve5150/app/weather_cache.json",
        ),
        CLOCK_LOCALTIME=os.environ.get("STEVE5150_CLOCK_LOCALTIME"),
        FRAME_TIME_ZONE_CONTROL="/etc/caribou/frame-time-zone",
    )
    if test_config:
        app.config.update(test_config)
    app.config["MAX_CONTENT_LENGTH"] = app.config["MAX_BATCH_BYTES"] + 2 * 1024 * 1024

    state.init_db(app.config["DATABASE"])

    @app.after_request
    def security_headers(response):
        # This service is intentionally a single-origin appliance UI. Keep
        # pairing URLs, session state and browser capabilities from leaking
        # into unrelated origins or embedded pages.
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self'; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "object-src 'none'; "
            "base-uri 'none'; "
            "form-action 'self'; "
            "frame-ancestors 'none'"
        )
        return response

    def client_ip() -> str | None:
        # Production is intended to bind only to 127.0.0.1 behind Caddy.
        # Trust X-Forwarded-For only from that local reverse proxy.
        if request.remote_addr in {"127.0.0.1", "::1"}:
            forwarded = request.headers.get("X-Forwarded-For", "").split(",", 1)[0].strip()
            if forwarded:
                return forwarded
        return request.remote_addr

    def require_expected_origin() -> tuple[dict[str, str], int] | None:
        expected = app.config["ORIGIN"]
        origin = request.headers.get("Origin")
        if origin != expected:
            return {"error": "origin_rejected"}, 403
        return None

    def access_mode_available():
        return app.config["HOME_ACCESS_MODE"] and not app.config["REMOTE_PANEL"] and local_remote_owner()

    def home_network_client():
        if (not access_mode_available() or request.remote_addr not in {"127.0.0.1", "::1"}
                or request.host != urlsplit(app.config["ORIGIN"]).netloc
                or request.headers.get("X-Forwarded-Proto") != "https"
                or not request.headers.get("X-Forwarded-For")):
            return False
        try:
            peer = ip_address(client_ip())
        except ValueError:
            return False
        if isinstance(peer, IPv6Address) and peer.ipv4_mapped:
            peer = peer.ipv4_mapped
        return any(peer in scope for scope in HOME_ADDRESS_RANGES)

    def authenticated_session(refresh: bool = True):
        token = request.cookies.get(SESSION_COOKIE, "")
        session = state.validate_session(
            app.config["DATABASE"],
            token,
            ttl_seconds=app.config["SESSION_TTL_SECONDS"],
            refresh=refresh,
        ) if token else None
        if session is None and home_network_client() and state.access_mode(app.config["DATABASE"])["home"]:
            return {"credential_id": None, "device_name": "Home Network", "home": True}
        return session

    def auth_required():
        session = authenticated_session()
        if not session:
            return None, (jsonify({"error": "authentication_required"}), 401)
        return session, None

    def direct_frame_request():
        return (request.remote_addr == "127.0.0.1" and request.host == "127.0.0.1:5151"
                and not any(name in request.headers for name in ("Origin", "Sec-Fetch-Site", "Forwarded"))
                and not any(name.lower().startswith("x-forwarded-") for name, _ in request.headers))

    def frame_session(feature):
        key = request.headers.get("X-Caribou-Frame-Key")
        if not app.config[feature] or not key or not direct_frame_request():
            return None, (jsonify({"error": "not_found"}), 404)
        try:
            expected = _access_key(app.config["FRAMEOS_FRAME_JSON"])
        except (FrameOSControlError, OSError, ValueError):
            return None, (jsonify({"error": "frameos_unavailable"}), 503)
        if not compare_digest(key.encode(), expected.encode()):
            return None, (jsonify({"error": "not_found"}), 404)
        return {"credential_id": None, "native": True}, None

    def settings_session(*, write=False, feature="NATIVE_SETTINGS"):
        # Browser requests still use CSMP passkeys and its exact origin.
        if "X-Caribou-Frame-Key" in request.headers:
            return frame_session(feature)
        failure = require_expected_origin() if write else None
        if failure:
            return None, failure
        session, failure = auth_required()
        return dict(session) if session is not None else None, failure

    photo_extensions = {".jpg", ".jpeg", ".png", ".heic", ".heif"}

    def photo_path(filename: object) -> Path | None:
        if not isinstance(filename, str):
            return None
        name = filename.strip()
        if not name or name.startswith(".") or Path(name).name != name:
            return None
        if Path(name).suffix.lower() not in photo_extensions:
            return None
        target = Path(app.config["ASSETS_DIR"]) / name
        try:
            if target.is_symlink() or not target.is_file():
                return None
        except OSError:
            return None
        return target

    def list_photos() -> list[dict[str, object]]:
        root = Path(app.config["ASSETS_DIR"])
        rows: list[dict[str, object]] = []
        try:
            entries = list(root.iterdir())
        except OSError:
            return rows
        for path in entries:
            if path.name.startswith(".") or path.suffix.lower() not in photo_extensions:
                continue
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                stat = path.stat()
            except OSError:
                continue
            rows.append(
                {
                    "name": path.name,
                    "bytes": stat.st_size,
                    "modifiedNs": stat.st_mtime_ns,
                }
            )
        rows.sort(key=lambda row: (-int(row["modifiedNs"]), str(row["name"]).lower()))
        return rows

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_error):
        return jsonify({"error": "request_too_large"}), 413

    @app.get("/photos")
    @app.get("/")
    def index():
        return render_template(
            "index.html",
            origin=app.config["ORIGIN"],
            max_file_mb=app.config["MAX_FILE_BYTES"] // (1024 * 1024),
            native_system_clock=bool(app.config["CLOCK_LOCALTIME"]),
            frame_time_zone_controls=frame_time_zone_enabled(),
            integrations_available=integrations_enabled(),
            access_mode_available=access_mode_available(),
        )

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True, "service": "steve-5150"})

    @app.get("/api/me")
    def api_me():
        session = authenticated_session()
        if not session:
            return jsonify({"authenticated": False})
        return jsonify(
            {
                "authenticated": True,
                "credentialId": session["credential_id"],
                "deviceName": session["device_name"],
                **({"homeNetwork": True} if dict(session).get("home") else {}),
            }
        )

    @app.post("/api/logout")
    def logout():
        rejected = require_expected_origin()
        if rejected:
            return rejected
        token = request.cookies.get(SESSION_COOKIE, "")
        state.revoke_session(app.config["DATABASE"], token)
        response = make_response(jsonify({"ok": True}))
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    @app.route("/api/access-mode", methods=["GET", "POST"])
    @app.route("/internal/touch/access-mode", methods=["GET", "POST"])
    def csmp_access_mode():
        if not access_mode_available():
            return jsonify({"error": "not_found"}), 404
        native = request.path.startswith("/internal/")
        if native:
            _, failure = frame_session("NATIVE_CONTROLS")
        else:
            failure = require_expected_origin() if request.method == "POST" else None
            if not failure:
                _, failure = auth_required()
        if failure:
            return failure
        database = app.config["DATABASE"]
        if request.method == "GET":
            return jsonify(state.access_mode(database))
        request.max_content_length = 4096
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or type(payload.get("home")) is not bool:
            return jsonify({"error": "invalid_mode"}), 400
        password = payload.get("password")
        if not isinstance(password, str) or not 8 <= len(password) <= 128:
            return jsonify({"error": "password_length"}), 400
        error = state.change_access_mode(database, home=payload["home"], password=password,
                                         confirm=payload.get("confirm"), native=native)
        if error:
            return jsonify({"error": error}), 429 if error == "try_later" else 403
        return jsonify(state.access_mode(database))

    @app.get("/api/pairing/status")
    def pairing_status():
        token = request.args.get("token", "")
        return jsonify({"pairing": state.validate_pairing_token(app.config["DATABASE"], token)})

    @app.post("/api/register/options")
    def register_options():
        rejected = require_expected_origin()
        if rejected:
            return rejected
        payload = request.get_json(silent=True) or {}
        token = str(payload.get("pairingToken") or "")
        device_name = str(payload.get("deviceName") or "").strip()
        if not state.validate_pairing_token(app.config["DATABASE"], token):
            return jsonify({"error": "pairing_not_available"}), 403
        if not (1 <= len(device_name) <= 48):
            return jsonify({"error": "invalid_device_name"}), 400

        existing = state.active_credentials(app.config["DATABASE"])
        options = generate_registration_options(
            rp_id=app.config["RP_ID"],
            rp_name=app.config["RP_NAME"],
            user_id=b"steve-owner-v1",
            user_name=app.config["OWNER_NAME"],
            user_display_name=app.config["OWNER_NAME"],
            exclude_credentials=[
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(row["credential_id"]))
                for row in existing
            ],
            authenticator_selection=AuthenticatorSelectionCriteria(
                authenticator_attachment=AuthenticatorAttachment.PLATFORM,
                resident_key=ResidentKeyRequirement.REQUIRED,
                user_verification=UserVerificationRequirement.REQUIRED,
            ),
        )
        flow_id = state.create_flow(
            app.config["DATABASE"],
            kind="register",
            challenge=options.challenge,
            ttl_seconds=app.config["FLOW_TTL_SECONDS"],
        )
        result = json.loads(options_to_json(options))
        result["flowId"] = flow_id
        result["deviceName"] = device_name
        return jsonify(result)

    @app.post("/api/register/verify")
    def register_verify():
        rejected = require_expected_origin()
        if rejected:
            return rejected
        payload = request.get_json(silent=True) or {}
        token = str(payload.get("pairingToken") or "")
        flow_id = str(payload.get("flowId") or "")
        device_name = str(payload.get("deviceName") or "").strip()
        credential = payload.get("credential")

        if not state.validate_pairing_token(app.config["DATABASE"], token):
            return jsonify({"error": "pairing_not_available"}), 403
        if not (1 <= len(device_name) <= 48) or not isinstance(credential, dict):
            return jsonify({"error": "invalid_registration"}), 400

        flow = state.consume_flow(app.config["DATABASE"], flow_id, "register")
        if not flow:
            return jsonify({"error": "registration_challenge_expired"}), 400

        try:
            verified = verify_registration_response(
                credential=credential,
                expected_challenge=bytes(flow["challenge"]),
                expected_rp_id=app.config["RP_ID"],
                expected_origin=app.config["ORIGIN"],
                require_user_verification=True,
            )
            credential_id = bytes_to_base64url(verified.credential_id)
            transports = credential.get("response", {}).get("transports", [])
            if not isinstance(transports, list):
                transports = []
            enrolled = state.enroll_credential(
                app.config["DATABASE"],
                pairing_token=token,
                credential_id=credential_id,
                public_key=verified.credential_public_key,
                sign_count=verified.sign_count,
                transports=[str(item) for item in transports],
                device_name=device_name,
                aaguid=verified.aaguid,
                backed_up=verified.credential_backed_up,
            )
            if not enrolled:
                return jsonify({"error": "pairing_not_available"}), 403
            state.write_audit(
                app.config["DATABASE"],
                event="credential_registered",
                result="success",
                credential_id=credential_id,
                source_ip=client_ip(),
                detail=device_name,
            )
            # Registration already required user verification, so successful
            # pairing may immediately create the same short-lived session that
            # a normal passkey unlock would create. This avoids making the
            # owner perform Face ID twice during first enrollment.
            session_token = state.create_session(
                app.config["DATABASE"],
                credential_id,
                ttl_seconds=app.config["SESSION_TTL_SECONDS"],
            )
            response = make_response(
                jsonify(
                    {
                        "ok": True,
                        "authenticated": True,
                        "credentialId": credential_id,
                        "deviceName": device_name,
                    }
                )
            )
            response.set_cookie(
                SESSION_COOKIE,
                session_token,
                max_age=app.config["SESSION_TTL_SECONDS"],
                secure=True,
                httponly=True,
                samesite="Strict",
                path="/",
            )
            return response
        except sqlite3.IntegrityError:
            return jsonify({"error": "credential_already_registered"}), 409
        except Exception as exc:
            state.write_audit(
                app.config["DATABASE"],
                event="credential_registered",
                result="failure",
                source_ip=client_ip(),
                detail=type(exc).__name__,
            )
            return jsonify({"error": "registration_verification_failed"}), 400

    @app.post("/api/auth/options")
    def auth_options():
        rejected = require_expected_origin()
        if rejected:
            return rejected
        credentials = state.active_credentials(app.config["DATABASE"])
        if not credentials:
            return jsonify({"error": "no_enrolled_devices"}), 409
        # Registration requires a resident/discoverable credential, so normal
        # unlock can let the platform authenticator discover the matching
        # passkey for this RP. Do not expose registered credential IDs to an
        # unauthenticated browser in allowCredentials.
        options = generate_authentication_options(
            rp_id=app.config["RP_ID"],
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        flow_id = state.create_flow(
            app.config["DATABASE"],
            kind="authenticate",
            challenge=options.challenge,
            ttl_seconds=app.config["FLOW_TTL_SECONDS"],
        )
        result = json.loads(options_to_json(options))
        result["flowId"] = flow_id
        return jsonify(result)

    @app.post("/api/auth/verify")
    def auth_verify():
        rejected = require_expected_origin()
        if rejected:
            return rejected
        payload = request.get_json(silent=True) or {}
        flow_id = str(payload.get("flowId") or "")
        credential = payload.get("credential")
        if not isinstance(credential, dict):
            return jsonify({"error": "invalid_authentication"}), 400

        credential_id = str(credential.get("id") or "")
        stored = state.credential_by_id(app.config["DATABASE"], credential_id)
        if not stored:
            return jsonify({"error": "credential_not_allowed"}), 403

        flow = state.consume_flow(app.config["DATABASE"], flow_id, "authenticate")
        if not flow:
            return jsonify({"error": "authentication_challenge_expired"}), 400

        try:
            verified = verify_authentication_response(
                credential=credential,
                expected_challenge=bytes(flow["challenge"]),
                expected_rp_id=app.config["RP_ID"],
                expected_origin=app.config["ORIGIN"],
                credential_public_key=bytes(stored["public_key"]),
                credential_current_sign_count=int(stored["sign_count"]),
                require_user_verification=True,
            )
            state.update_credential_use(
                app.config["DATABASE"], credential_id, verified.new_sign_count
            )
            session_token = state.create_session(
                app.config["DATABASE"],
                credential_id,
                ttl_seconds=app.config["SESSION_TTL_SECONDS"],
            )
            state.write_audit(
                app.config["DATABASE"],
                event="authentication",
                result="success",
                credential_id=credential_id,
                source_ip=client_ip(),
            )
            response = make_response(
                jsonify({"ok": True, "deviceName": stored["device_name"]})
            )
            response.set_cookie(
                SESSION_COOKIE,
                session_token,
                max_age=app.config["SESSION_TTL_SECONDS"],
                secure=True,
                httponly=True,
                samesite="Strict",
                path="/",
            )
            return response
        except Exception as exc:
            state.write_audit(
                app.config["DATABASE"],
                event="authentication",
                result="failure",
                credential_id=credential_id,
                source_ip=client_ip(),
                detail=type(exc).__name__,
            )
            return jsonify({"error": "authentication_verification_failed"}), 403

    @app.post("/api/upload")
    def upload():
        rejected = require_expected_origin()
        if rejected:
            return rejected
        session, failure = auth_required()
        if failure:
            return failure

        files = request.files.getlist("files")
        if not files:
            return jsonify({"error": "no_files"}), 400

        assets_dir = Path(app.config["ASSETS_DIR"])
        staging_dir = Path(app.config["STAGING_DIR"])
        results: list[dict[str, Any]] = []
        successes = 0

        for item in files:
            try:
                stored = store_upload(
                    item,
                    assets_dir=assets_dir,
                    staging_dir=staging_dir,
                    max_file_bytes=app.config["MAX_FILE_BYTES"],
                    min_free_bytes=app.config["MIN_FREE_BYTES"],
                )
                successes += 1
                state.write_audit(
                    app.config["DATABASE"],
                    event="upload",
                    result="success",
                    credential_id=session["credential_id"],
                    source_ip=client_ip(),
                    original_filename=stored.original_filename,
                    stored_filename=stored.stored_filename,
                    byte_count=stored.byte_count,
                    sha256=stored.sha256,
                )
                results.append(
                    {
                        "ok": True,
                        "originalName": stored.original_filename,
                        "storedName": stored.stored_filename,
                        "bytes": stored.byte_count,
                        "sha256": stored.sha256,
                    }
                )
            except UploadRejected as exc:
                state.write_audit(
                    app.config["DATABASE"],
                    event="upload",
                    result="rejected",
                    credential_id=session["credential_id"],
                    source_ip=client_ip(),
                    original_filename=item.filename,
                    detail=str(exc),
                )
                results.append(
                    {
                        "ok": False,
                        "originalName": item.filename,
                        "error": str(exc),
                    }
                )
            except Exception as exc:
                state.write_audit(
                    app.config["DATABASE"],
                    event="upload",
                    result="failure",
                    credential_id=session["credential_id"],
                    source_ip=client_ip(),
                    original_filename=item.filename,
                    detail=type(exc).__name__,
                )
                results.append(
                    {
                        "ok": False,
                        "originalName": item.filename,
                        "error": "Server failed to store this file",
                    }
                )

        if successes == len(files):
            status = 200
        elif successes == 0:
            status = 400
        else:
            status = 207
        return jsonify({"results": results, "uploaded": successes, "total": len(files)}), status

    @app.get("/api/photos")
    def photos():
        session, failure = auth_required()
        if failure:
            return failure
        rows = list_photos()
        return jsonify({"photos": rows, "count": len(rows)})

    @app.get("/api/photos/view")
    def photo_view():
        session, failure = auth_required()
        if failure:
            return failure
        target = photo_path(request.args.get("name"))
        if target is None:
            return jsonify({"error": "photo_not_found"}), 404
        return send_file(target, conditional=False, max_age=0)

    wifi_preferences_file = Path(app.config["DATABASE"]).with_name("wifi_strength.json")

    def valid_wifi_preferences(data):
        return (isinstance(data, dict) and set(data) == {"style", "mirror"}
                and data["style"] in ("bars", "percent", "bar") and type(data["mirror"]) is bool)

    def wifi_preferences():
        data = display_control.load_json(wifi_preferences_file)
        return data if valid_wifi_preferences(data) else {"style": "bars", "mirror": False}

    @app.get("/internal/wifi-strength")
    def wifi_strength_reading():
        # Fast, read-only FrameOS timer. No addresses, SSIDs, or preferences.
        if not app.config["NATIVE_CONTROLS"] or not direct_frame_request():
            return jsonify({"error": "not_found"}), 404
        return jsonify(support.wifi_strength())

    @app.route("/internal/touch/wifi-strength", methods=["GET", "POST"])
    def touch_wifi_strength():
        _, failure = frame_session("NATIVE_CONTROLS")
        if failure:
            return failure
        if request.method == "POST":
            request.max_content_length = 512
            preferences = request.get_json(silent=True)
            if not valid_wifi_preferences(preferences):
                return jsonify({"error": "invalid_wifi_strength_settings"}), 400
            try:
                display_control.atomic_json(wifi_preferences_file, preferences)
            except OSError:
                return jsonify({"error": "wifi_strength_save_failed"}), 503
        else:
            preferences = wifi_preferences()
        return jsonify({**preferences, **support.wifi_strength()})

    @app.get("/internal/touch/photos")
    def touch_photos():
        _, failure = frame_session("NATIVE_CONTROLS")
        if failure:
            return failure
        sort = request.args.get("sort", "newest")
        page = request.args.get("page", default=0, type=int)
        sorts = {
            "newest": lambda row: (-row["modifiedNs"], row["name"].casefold()),
            "oldest": lambda row: (row["modifiedNs"], row["name"].casefold()),
            "name": lambda row: row["name"].casefold(),
            "largest": lambda row: (-row["bytes"], row["name"].casefold()),
        }
        if sort not in sorts or page < 0:
            return jsonify({"error": "invalid_photo_page"}), 400
        rows = sorted(list_photos(), key=sorts[sort])
        page = min(page, max(0, (len(rows) - 1) // 6))
        offset = page * 6
        return jsonify({"photos": rows[offset:offset + 6], "page": page, "total": len(rows),
                        "hasMore": offset + 6 < len(rows)})

    @app.get("/internal/touch/photo-preview")
    def touch_photo_preview():
        _, failure = frame_session("NATIVE_CONTROLS")
        if failure:
            return failure
        path = photo_path(request.args.get("name"))
        if path is None:
            return jsonify({"error": "photo_not_found"}), 404
        from PIL import Image, ImageOps
        from .image_optimize import open_preview

        try:
            with open_preview(path) as source:
                if source.width * source.height > 20_000_000:
                    return jsonify({"error": "photo_preview_unavailable"}), 422
                scaled = ImageOps.contain(ImageOps.exif_transpose(source).convert("RGB"), (592, 333))
            canvas = Image.new("RGB", (592, 333), "#111d33")
            canvas.paste(scaled, ((592 - scaled.width) // 2, (333 - scaled.height) // 2))
            for quality in (75, 62, 49, 36):
                buffer = BytesIO()
                canvas.save(buffer, format="JPEG", quality=quality, optimize=True)
                if buffer.tell() <= 40 * 1024:
                    data = b64encode(buffer.getvalue()).decode("ascii")
                    return jsonify({"preview": "data:image/jpeg;base64," + data})
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
        return jsonify({"error": "photo_preview_unavailable"}), 422

    @app.post("/api/photos/delete")
    def photo_delete():
        session, failure = settings_session(write=True, feature="NATIVE_CONTROLS")
        if failure:
            return failure
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "delete_confirmation_required"}), 400
        filename = payload.get("filename")
        confirm_name = payload.get("confirmName")
        if not isinstance(filename, str) or confirm_name != filename:
            return jsonify({"error": "delete_confirmation_required"}), 400

        try:
            # Serialize the final-photo check and unlink across threads and
            # overlapping Gunicorn workers during a graceful reload.
            with state.connect(app.config["DATABASE"]) as connection:
                connection.execute("BEGIN IMMEDIATE")
                target = photo_path(filename)
                if target is None:
                    return jsonify({"error": "photo_not_found"}), 404
                if len(list_photos()) <= 1:
                    return jsonify({"error": "cannot_delete_last_photo"}), 409
                byte_count = target.stat().st_size
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                target.unlink()
        except (OSError, sqlite3.OperationalError):
            return jsonify({"error": "photo_delete_failed"}), 500

        refresh_result = "not_requested"
        try:
            frame = refresh_slideshow_if_active(
                app.config["FRAMEOS_FRAME_JSON"],
                base_url=app.config["FRAMEOS_BASE_URL"],
            )
            refresh_result = str(frame.get("sceneName") or "ok")
        except FrameOSControlError:
            refresh_result = "frameos_unavailable"

        state.write_audit(
            app.config["DATABASE"],
            event="photo_deleted",
            result="success",
            credential_id=session["credential_id"],
            source_ip=client_ip(),
            original_filename=filename,
            stored_filename=filename,
            byte_count=byte_count,
            sha256=digest,
            detail=refresh_result,
        )
        rows = list_photos()
        return jsonify({"ok": True, "deleted": filename, "count": len(rows)})

    def local_remote_owner():
        # A remote passkey cannot replace this frame's approved tailnet account.
        rp=app.config['RP_ID']
        return (isinstance(rp,str) and rp.endswith('.local') and bool(rp[:-6])
                and '.' not in rp[:-6] and app.config['ORIGIN']=='https://'+rp+':5150')

    @app.get('/api/remote-access')
    def remote_access_status():
        session, failure = settings_session(feature="NATIVE_CONTROLS")
        if failure:return failure
        if dict(session).get("home"):
            return jsonify({"error": "passkey_required"}), 403
        owner=local_remote_owner()
        remote=tailscale_control.status(owner=owner)
        if owner and remote.get('loginUrl'):
            from .qr_image import png_data_uri
            remote['loginQr']=png_data_uri(remote['loginUrl'])
        if remote.get('webEnabled') and remote.get('url'):
            from .qr_image import png_data_uri
            remote['accessQr']=png_data_uri(remote['url'])
        if session.get("native"):
            remote.pop("loginUrl", None)
        return jsonify({'remoteAccess':remote,'localOwner':owner})

    @app.post('/api/remote-access')
    def remote_access_action():
        session, failure = settings_session(write=True, feature="NATIVE_CONTROLS")
        if failure:return failure
        if not local_remote_owner() or dict(session).get("home"):
            return jsonify({'error':'local_owner_required'}),403
        try:outcome=tailscale_control.request_action(request.get_json(silent=True))
        except ValueError:return jsonify({'error':'confirmation_required'}),400
        return jsonify(outcome),200 if outcome['ok'] else 503

    @app.post('/api/remote-access/invite')
    def remote_access_invite():
        session, failure = settings_session(write=True, feature="NATIVE_CONTROLS")
        if failure:return failure
        if not local_remote_owner() or dict(session).get("home"):
            return jsonify({'error':'local_owner_required'}),403
        if request.get_json(silent=True)!={'confirmation':'Pair'}:
            return jsonify({'error':'confirmation_required'}),400
        remote=tailscale_control.status()
        if not remote.get('webEnabled') or not remote.get('url'):
            return jsonify({'error':'remote_access_not_ready'}),409
        from .qr_image import png_data_uri
        token,expires=state.open_pairing(app.config['DATABASE'],ttl_seconds=300)
        url=remote['url']+'/?pair='+token
        invitation = {'qr': png_data_uri(url), 'expires': expires}
        if not session.get("native"):
            invitation['url'] = url
        return jsonify(invitation)

    @app.get("/api/startup-splash")
    def get_startup_splash():
        session, failure = auth_required()
        if failure:
            return failure
        try:
            catalog = startup_splash.artwork_catalog()
            preferences = startup_splash.preferences(app.config["STARTUP_SPLASH_FILE"], catalog)
            return jsonify({**preferences, "catalog": catalog, "installed": startup_splash.installed(catalog is not None)})
        except (OSError, ValueError, KeyError, TypeError):
            return jsonify({"error": "splash_settings_unavailable"}), 503

    @app.get("/api/startup-splash/preview/<name>")
    def preview_startup_splash(name):
        session, failure = auth_required()
        if failure:
            return failure
        catalog = startup_splash.artwork_catalog()
        if catalog is None or name not in [
            *catalog["general"], *catalog["holidays"].values(), *catalog["previewOnly"],
            *(image for pool in catalog.get("holidayPools", {}).values() for image in pool),
        ]:
            return jsonify({"error": "splash_not_found"}), 404
        return send_file(startup_splash.ARTWORK / name, mimetype="image/png", max_age=0)

    @app.post("/api/startup-splash")
    def set_startup_splash():
        rejected = require_expected_origin()
        if rejected:
            return rejected
        session, failure = auth_required()
        if failure:
            return failure
        try:
            startup_splash.save(app.config["STARTUP_SPLASH_FILE"], request.get_json(silent=True),
                                startup_splash.artwork_catalog())
            return jsonify({"ok": True})
        except ValueError:
            return jsonify({"error": "invalid_splash_setting"}), 400
        except OSError:
            return jsonify({"error": "splash_settings_unavailable"}), 503

    def support_diagnostics():
        result = support.diagnostics()
        result["lastWeatherUpdateAt"] = support.last_weather_update(app.config["WEATHER_CACHE_FILE"])
        return result

    @app.get("/api/support")
    def get_support():
        session, failure = settings_session(feature="NATIVE_CONTROLS")
        if failure:
            return failure
        if session.get("native"):
            return jsonify({"diagnostics": support_diagnostics()})
        return jsonify({"remoteSupport": support.remote_status(), "diagnostics": support_diagnostics(), "controls": support_control.status()})

    @app.post("/api/support/action")
    def support_action():
        rejected = require_expected_origin()
        if rejected:
            return rejected
        session, failure = auth_required()
        if failure:
            return failure
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or set(payload) != {"action", "confirmation"}:
            return jsonify({"error":"invalid_action"}), 400
        action = payload.get("action")
        if not isinstance(action, str) or action not in support_control.CONFIRMATIONS or payload.get("confirmation") != support_control.CONFIRMATIONS[action]:
            return jsonify({"error":"confirmation_required"}), 400
        try:
            state.write_audit(app.config["DATABASE"], event="remote_support", result="requested",
                              credential_id=session["credential_id"], source_ip=client_ip(), detail=action)
        except (OSError, sqlite3.Error):
            return jsonify({"error":"support_audit_unavailable"}), 503
        outcome = support_control.request_action(action)
        return jsonify(outcome), 200 if outcome["ok"] else 429 if outcome.get("error")=="cooldown" else 503

    @app.post("/api/support/bundle")
    def download_support_bundle():
        rejected = require_expected_origin()
        if rejected:
            return rejected
        session, failure = auth_required()
        if failure:
            return failure
        payload = {"remoteSupport": support.remote_status(), "diagnostics": support_diagnostics()}
        response = make_response(json.dumps(support_bundle.build(app.config, payload), indent=2) + "\n")
        response.headers["Content-Type"] = "application/json"
        response.headers["Content-Disposition"] = 'attachment; filename="frameos-support.json"'
        return response

    @app.post("/internal/touch/support-export")
    def export_touch_support():
        _, failure = frame_session("NATIVE_CONTROLS")
        if failure:
            return failure
        if request.get_json(silent=True) != {}:
            return jsonify({"error": "invalid_support_request"}), 400
        folder = Path(app.config["DATABASE"]).parent / "support-exports"
        filename = "caribou-support.json"
        temporary = None
        try:
            folder.mkdir(mode=0o700, exist_ok=True)
            if folder.is_symlink():
                raise OSError("Unsafe support export directory")
            payload = {"remoteSupport": support.remote_status(), "diagnostics": support_diagnostics()}
            bundle = support_bundle.build(app.config, payload)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(bundle, stream, indent=2)
                stream.write("\n")
            temporary.replace(folder / filename)
        except (OSError, ValueError):
            return jsonify({"error": "support_export_failed"}), 503
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return jsonify({"filename": filename})

    @app.get("/internal/frame-status")
    def local_frame_status():
        # Caddy always supplies X-Forwarded-For. Only the native local runtime
        # reaches this listener directly, just as for the weather overlay.
        if request.remote_addr not in {"127.0.0.1", "::1"} or request.headers.get("X-Forwarded-For"):
            return jsonify({"error": "local_only"}), 403
        return jsonify(frame_status_snapshot(app.config))

    @app.get("/api/status")
    def status():
        session, failure = settings_session(feature="NATIVE_CONTROLS")
        if failure:
            return failure

        assets_dir = Path(app.config["ASSETS_DIR"])
        try:
            photo_files = [
                path
                for path in assets_dir.iterdir()
                if path.is_file()
                and not path.name.startswith(".")
                and path.suffix.lower() in {".jpg", ".jpeg", ".png", ".heic", ".heif"}
            ]
        except OSError:
            photo_files = []

        photo_bytes = 0
        for path in photo_files:
            try:
                photo_bytes += path.stat().st_size
            except OSError:
                pass

        try:
            disk = shutil.disk_usage(assets_dir)
            storage = {
                "totalBytes": disk.total,
                "freeBytes": disk.free,
                "usedBytes": disk.used,
            }
        except OSError:
            storage = {"totalBytes": None, "freeBytes": None, "usedBytes": None}

        try:
            frame = get_frameos_status(
                app.config["FRAMEOS_FRAME_JSON"],
                base_url=app.config["FRAMEOS_BASE_URL"],
            )
            frame["available"] = True
        except FrameOSControlError:
            frame = {
                "available": False,
                "sceneId": None,
                "sceneName": "Unavailable",
                "slideshowInterval": None,
                "fadeEnabled": None,
            }

        try:
            uptime_seconds = int(float(Path("/proc/uptime").read_text().split()[0]))
        except (OSError, ValueError, IndexError):
            uptime_seconds = None

        try:
            screen = display_control.status_payload(app.config["DISPLAY_CONTROL_STATUS"])
        except OSError:
            screen = {"ready": False, "applied": False}
        try:
            last_upload = state.last_successful_upload(app.config["DATABASE"])
        except sqlite3.Error:
            last_upload = None

        return jsonify(
            {
                "uploader": {"available": True},
                "network": network_addresses(),
                "drives": storage_status(),
                "securityUpdates": _security_updates_status(),
                "backupPanel": backup_panel_status(app.config['ASSETS_DIR'],screen.get('timezone') or 'UTC'),
                "backups": backup_status(app.config["BACKUP_DIR"]),
                "display": screen,
                "lastUploadAt": last_upload,
                "photos": {"count": len(photo_files), "bytes": photo_bytes},
                "storage": storage,
                "frameos": frame,
                "uptimeSeconds": uptime_seconds,
                "allowedIntervals": list(ALLOWED_INTERVALS),
            }
        )

    @app.get("/api/slideshow")
    def get_slideshow():
        session, failure = settings_session()
        if failure:
            return failure
        try:
            frame = get_frameos_status(
                app.config["FRAMEOS_FRAME_JSON"],
                base_url=app.config["FRAMEOS_BASE_URL"],
            )
        except FrameOSControlError:
            return jsonify({"error": "frameos_unavailable"}), 503
        return jsonify(
            {
                "intervalSeconds": frame["slideshowInterval"],
                "imageOrder": frame.get("imageOrder"),
                "fadeEnabled": frame["fadeEnabled"],
                "allowedIntervals": list(ALLOWED_INTERVALS),
            }
        )

    @app.post("/api/slideshow")
    def update_slideshow():
        rejected = require_expected_origin()
        if rejected:
            return rejected
        session, failure = auth_required()
        if failure:
            return failure

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "invalid_interval"}), 400
        interval = payload.get("intervalSeconds")
        if type(interval) is not int:
            return jsonify({"error": "invalid_interval"}), 400
        if interval not in ALLOWED_INTERVALS:
            return jsonify({"error": "invalid_interval"}), 400

        try:
            frame = set_slideshow_interval(
                app.config["FRAMEOS_FRAME_JSON"],
                interval,
                base_url=app.config["FRAMEOS_BASE_URL"],
            )
        except (FrameOSControlError, ValueError):
            return jsonify({"error": "frameos_unavailable"}), 503

        state.write_audit(
            app.config["DATABASE"],
            event="slideshow_interval_updated",
            result="success",
            credential_id=session["credential_id"],
            source_ip=client_ip(),
            detail=str(interval),
        )
        return jsonify(
            {
                "ok": True,
                "intervalSeconds": frame["slideshowInterval"],
                "fadeEnabled": frame["fadeEnabled"],
                "sceneName": frame["sceneName"],
            }
        )

    @app.post("/api/slideshow/order")
    def update_slideshow_order():
        rejected = require_expected_origin()
        if rejected:return rejected
        session, failure = auth_required()
        if failure:return failure
        payload=request.get_json(silent=True)
        order=payload.get("imageOrder") if isinstance(payload,dict) else None
        if not isinstance(order,str) or order not in ALLOWED_ORDERS:
            return jsonify({"error":"invalid_photo_order"}),400
        try:
            frame=set_slideshow_order(app.config["FRAMEOS_FRAME_JSON"],order,base_url=app.config["FRAMEOS_BASE_URL"])
        except FrameOSControlError:
            return jsonify({"error":"frameos_unavailable"}),503
        state.write_audit(app.config["DATABASE"],event="slideshow_order_updated",result="success",credential_id=session["credential_id"],source_ip=client_ip(),detail=order)
        return jsonify({"ok":True,"imageOrder":frame.get("imageOrder"),"intervalSeconds":frame.get("slideshowInterval")})

    @app.post("/api/slideshow/preferences")
    def update_frame_slideshow():
        if "X-Caribou-Frame-Key" not in request.headers:
            return jsonify({"error": "not_found"}), 404
        session, failure = settings_session(write=True)
        if failure:
            return failure
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or set(payload) != {"intervalSeconds", "imageOrder"}:
            return jsonify({"error": "invalid_slideshow_preferences"}), 400
        interval, order = payload["intervalSeconds"], payload["imageOrder"]
        if type(interval) is not int or interval not in ALLOWED_INTERVALS or order not in ALLOWED_ORDERS:
            return jsonify({"error": "invalid_slideshow_preferences"}), 400
        from .frameos_control import set_slideshow_preferences
        try:
            frame = set_slideshow_preferences(app.config["FRAMEOS_FRAME_JSON"], interval, order,
                                              base_url=app.config["FRAMEOS_BASE_URL"], wait=False)
        except (FrameOSControlError, ValueError):
            return jsonify({"error": "frameos_unavailable"}), 503
        state.write_audit(app.config["DATABASE"], event="slideshow_preferences_requested", result="success",
                          credential_id=session["credential_id"], source_ip=client_ip(), detail=f"{interval} {order}")
        return jsonify({"ok": True, "intervalSeconds": frame["slideshowInterval"], "imageOrder": frame["imageOrder"]}), 202

    @app.get("/api/system-control")
    def get_system_control():
        session, failure = settings_session(feature="NATIVE_CONTROLS")
        if failure:
            return failure
        capability = system_control.capabilities()
        if _power_paused():
            capability = {**capability, "powerPaused": True,
                          "actions": [name for name in capability["actions"] if name not in POWER_ACTIONS]}
        return jsonify(capability)

    @app.post("/api/system-control")
    def update_system_control():
        session, failure = settings_session(write=True, feature="NATIVE_CONTROLS")
        if failure:
            return failure
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "invalid_system_action"}), 400
        action = payload.get("action")
        if not isinstance(action, str) or action not in system_control.CONFIRMATIONS:
            return jsonify({"error": "invalid_system_action"}), 400
        if session.get("native") and action not in {"restart-frameos", "restart-uploader"}:
            return jsonify({"error": "invalid_system_action"}), 400
        if payload.get("confirmation") != system_control.CONFIRMATIONS[action]:
            return jsonify({"error": "confirmation_required"}), 400
        capability = system_control.capabilities()
        if not capability["ready"] or action not in capability["actions"]:
            return jsonify({"error": "system_control_not_ready"}), 503
        try:
            state.write_audit(app.config["DATABASE"], event="system_control", result="requested",
                              credential_id=session["credential_id"], source_ip=client_ip(), detail=action)
        except (OSError, sqlite3.Error):
            return jsonify({"error": "system_audit_unavailable"}), 503
        if action in POWER_ACTIONS and _power_paused():
            outcome = {"ok": False, "error": "security_update_in_progress"}
        else:
            outcome = system_control.request_action(action)
        try:
            state.write_audit(app.config["DATABASE"], event="system_control", result="success" if outcome["ok"] else "failure",
                              credential_id=session["credential_id"], source_ip=client_ip(), detail=action)
        except (OSError, sqlite3.Error):
            app.logger.exception("Could not record system control outcome")
        if outcome.get("error") == "security_update_in_progress":
            return jsonify(outcome), 409
        return jsonify(outcome), (200 if action == "restart-frameos" else 202) if outcome["ok"] else (429 if outcome.get("error") == "cooldown" else 503)

    @app.get("/api/display-control")
    def get_display_control():
        session, failure = settings_session()
        if failure:
            return failure
        return jsonify(display_control.status_payload(app.config["DISPLAY_CONTROL_STATUS"]))

    @app.post("/api/display-control")
    def update_display_control():
        session, failure = settings_session(write=True)
        if failure:
            return failure
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or payload.get("mode") not in ("awake", "asleep", "auto"):
            return jsonify({"error": "invalid_display_action"}), 400
        return request_screen_mode(payload["mode"], session["credential_id"])

    def request_screen_mode(mode, credential_id):
        if not display_control.status_payload(app.config["DISPLAY_CONTROL_STATUS"])["ready"]:
            return jsonify({"error": "display_control_not_ready"}), 503
        try:
            with state.connect(app.config["DATABASE"]) as connection:
                connection.execute("BEGIN IMMEDIATE")
                schedule = as_api(load_schedule(app.config["DISPLAY_SCHEDULE_FILE"]))
                capability = display_control.status_payload(app.config["DISPLAY_CONTROL_STATUS"])
                if mode != "auto" and schedule["timezone"] != "America/Chicago" and not capability.get("timezoneSupported"):
                    return jsonify({"error": "Activate the location-linked scheduler before using manual screen controls in another time zone."}), 503
                command = display_control.make_request(mode, schedule)
                display_control.atomic_json(app.config["DISPLAY_CONTROL_FILE"], command)
        except (OSError, ValueError):
            return jsonify({"error": "display_control_write_failed"}), 500
        state.write_audit(app.config["DATABASE"], event="display_control_requested", result="success",
                          credential_id=credential_id, source_ip=client_ip(), detail=mode)
        return jsonify({"ok": True, "requestId": command["requestId"], "mode": command["mode"]}), 202

    def integrations_enabled():
        return app.config["CARIBOU_INTEGRATIONS"] and request.host == urlsplit(app.config["ORIGIN"]).netloc

    @app.get("/integrations")
    def integrations_page():
        if not integrations_enabled():
            return "", 404
        if not authenticated_session():
            return redirect("/")
        return render_template("integrations.html")

    @app.route("/api/integrations", methods=["GET", "POST"])
    def integration_settings():
        if not integrations_enabled():
            return jsonify({"error": "not_found"}), 404
        _, failure = settings_session(write=request.method == "POST")
        if failure:
            return failure
        from . import calendar_connections, voice_switch
        folder = Path(app.config["DATABASE"]).parent
        calendar_path, voice_path = folder / "calendar.json", folder / "voice-key.json"
        if request.method == "GET":
            return jsonify({"calendar": calendar_connections.public_status(calendar_path), "voice": voice_path.is_file()})
        request.max_content_length = calendar_connections.LIMIT + 8192
        try:
            if request.mimetype == "multipart/form-data":
                upload = request.files.get("calendar")
                if upload is None:
                    raise ValueError("Missing file")
                zone = ZoneInfo(system_timezone() or "America/Chicago")
                contents = upload.read(calendar_connections.LIMIT + 1)
                events = calendar_connections.occurrences(contents, "file", zone)
                calendar_connections.configure(calendar_path, "file", events=events, contents=contents)
                return jsonify({"ok": True})
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict):
                raise ValueError("Invalid action")
            action = payload.get("action")
            if action == "calendar-connect":
                url = calendar_connections.valid_feed(payload.get("provider"), payload.get("url"))
                calendar_connections.configure(calendar_path, payload["provider"], url=url)
            elif action == "calendar-remove":
                calendar_connections.configure(calendar_path, payload.get("provider"))
            elif action == "voice-create":
                return jsonify({"token": voice_switch.rotate(voice_path)})
            elif action == "voice-disable":
                voice_path.unlink(missing_ok=True)
            else:
                raise ValueError("Invalid action")
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            return jsonify({"error": "integration_settings_failed"}), 400
        return jsonify({"ok": True})

    @app.post("/internal/touch/calendar")
    def touch_calendar():
        if not app.config["CARIBOU_INTEGRATIONS"]:
            return jsonify({"error": "not_found"}), 404
        _, failure = frame_session("NATIVE_CONTROLS")
        if failure:
            return failure
        from . import calendar_connections

        request.max_content_length = 16 * 1024
        payload = request.get_json(silent=True)
        if (not isinstance(payload, dict) or set(payload) != {"provider", "url"}
                or not isinstance(payload["provider"], str)
                or payload["provider"] not in calendar_connections.PROVIDERS
                or not isinstance(payload["url"], str)):
            return jsonify({"error": "Choose Google or Outlook and enter an iCalendar link."}), 400
        path = Path(app.config["DATABASE"]).with_name("calendar.json")
        try:
            calendar_connections.configure(path, payload["provider"], url=payload["url"])
        except ValueError:
            return jsonify({"error": "Use a published HTTPS iCalendar link from the selected provider."}), 400
        except OSError:
            return jsonify({"error": "Could not save the calendar link. Try again."}), 503
        return jsonify({"ok": True})

    @app.route("/integrations/screen", methods=["GET", "POST"])
    def integration_screen():
        if not integrations_enabled():
            return jsonify({"error": "not_found"}), 404
        from . import voice_switch
        path = Path(app.config["DATABASE"]).with_name("voice-key.json")
        if (request.headers.get("Origin") or request.remote_addr != "127.0.0.1"
                or not voice_switch.accepts(path, request.headers.get("Authorization", ""), client_ip())):
            return jsonify({"error": "authentication_required"}), 401
        if request.method == "GET":
            status = display_control.status_payload(app.config["DISPLAY_CONTROL_STATUS"])
            if not status.get("ready") or type(status.get("screenAwake")) is not bool:
                return jsonify({"error": "display_control_not_ready"}), 503
            return jsonify({"on": status["screenAwake"]})
        request.max_content_length = 1024
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or type(body.get("on")) is not bool:
            return jsonify({"error": "invalid_display_action"}), 400
        return request_screen_mode("awake" if body["on"] else "asleep", None)

    def system_timezone():
        localtime = app.config["CLOCK_LOCALTIME"]
        if localtime:
            try:
                timezone = Path(localtime).resolve(strict=True).relative_to("/usr/share/zoneinfo").as_posix()
                ZoneInfo(timezone)
                return timezone
            except (OSError, ValueError, KeyError):
                pass
        return None

    def frame_time_zone_enabled():
        return bool(app.config["CLOCK_LOCALTIME"]) and Path(app.config["FRAME_TIME_ZONE_CONTROL"]).is_file()

    @app.get("/api/time-zone")
    def get_time_zone():
        _, failure = settings_session()
        if failure:
            return failure
        if not frame_time_zone_enabled():
            return jsonify({"error": "Frame time-zone controls are unavailable."}), 404
        try:
            zone = system_timezone() or load_schedule(app.config["DISPLAY_SCHEDULE_FILE"]).timezone
        except (OSError, ValueError):
            return jsonify({"error": "Frame time zone is unavailable."}), 503
        return jsonify(timeZone=zone, timeZones=sorted(available_timezones()))

    @app.post("/api/time-zone")
    def update_time_zone():
        session, failure = settings_session(write=True)
        if failure:
            return failure
        if not frame_time_zone_enabled():
            return jsonify({"error": "Frame time-zone controls are unavailable."}), 404
        payload = request.get_json(silent=True)
        zone = payload.get("timeZone") if isinstance(payload, dict) and set(payload) == {"timeZone"} else None
        if not isinstance(zone, str) or len(zone) > 100 or zone not in available_timezones():
            return jsonify({"error": "Choose a valid time zone."}), 400
        action = "settings-time-zone"
        broker = HTTPConnection("127.0.0.1", 8788, timeout=19)
        try:
            key = _access_key(app.config["FRAMEOS_FRAME_JSON"])
            with state.connect(app.config["DATABASE"]) as connection:
                connection.execute("BEGIN IMMEDIATE")
                broker.request("POST", "/" + action + "?" + urlencode({"zone": zone}), body=b"", headers={
                    "X-SteveOS-Action": action,
                    "X-Caribou-Frame-Key": key,
                })
                with broker.getresponse() as response:
                    if response.status != 204:
                        return jsonify({"error": "Could not save the frame time zone. Try again."}), 503
                applied = system_timezone() or zone
        except (FrameOSControlError, OSError, HTTPException, sqlite3.Error, ValueError):
            return jsonify({"error": "Could not save the frame time zone. Try again."}), 503
        finally:
            broker.close()
        state.write_audit(
            app.config["DATABASE"], event="frame_time_zone_updated", result="success",
            credential_id=session["credential_id"], source_ip=client_ip(), detail=applied,
        )
        try:
            refresh_widgets_if_active(app.config["FRAMEOS_FRAME_JSON"], base_url=app.config["FRAMEOS_BASE_URL"])
        except (FrameOSControlError, OSError, ValueError):
            pass
        return jsonify(ok=True, timeZone=applied)

    def linked_schedule_timezone(weather_settings=None):
        if app.config["CLOCK_LOCALTIME"]:
            return system_timezone()
        if (weather_settings is not None and
                (weather_settings.location is not None or weather_settings.enabled or weather_settings.clockEnabled)):
            return weather_api_payload(weather_settings, None)["timezone"]
        return None

    def frame_weather_payload(settings, cache):
        use_system_timezone = bool(app.config["CLOCK_LOCALTIME"])
        timezone = system_timezone()
        if use_system_timezone and timezone is None:
            try:
                timezone = load_schedule(app.config["DISPLAY_SCHEDULE_FILE"]).timezone
            except (OSError, ValueError):
                pass
        payload = weather_api_payload(settings, cache, clock_timezone=timezone)
        if use_system_timezone:
            payload["usesSystemTimezone"] = True
        return payload

    @app.get("/api/display-schedule")
    def get_display_schedule():
        session, failure = settings_session()
        if failure:
            return failure
        try:
            schedule = load_schedule(app.config["DISPLAY_SCHEDULE_FILE"])
        except (OSError, ValueError, json.JSONDecodeError):
            return jsonify({"error": "schedule_unavailable"}), 500
        return jsonify(as_api(schedule))

    @app.post("/api/display-schedule")
    def update_display_schedule():
        session, failure = settings_session(write=True)
        if failure:
            return failure
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "invalid_schedule"}), 400
        try:
            with state.connect(app.config["DATABASE"]) as connection:
                connection.execute("BEGIN IMMEDIATE")
                previous = load_schedule(app.config["DISPLAY_SCHEDULE_FILE"])
                weather_settings = None if app.config["CLOCK_LOCALTIME"] else load_weather_settings(app.config["WEATHER_SETTINGS_FILE"])
                timezone = linked_schedule_timezone(weather_settings) or previous.timezone
                schedule = schedule_from_json({**payload, "timezone": timezone})
                save_schedule(app.config["DISPLAY_SCHEDULE_FILE"], schedule)
                if Path(app.config["DISPLAY_CONTROL_FILE"]).exists():
                    display_control.atomic_json(app.config["DISPLAY_CONTROL_FILE"],
                                               display_control.make_request("auto", as_api(schedule)))
        except ValueError:
            return jsonify({"error": "invalid_schedule"}), 400
        except (OSError, sqlite3.Error):
            return jsonify({"error": "schedule_write_failed"}), 500
        state.write_audit(
            app.config["DATABASE"],
            event="display_schedule_updated",
            result="success",
            credential_id=session["credential_id"],
            source_ip=client_ip(),
            detail=json.dumps(as_api(schedule), separators=(",", ":"), sort_keys=True),
        )
        return jsonify({"ok": True, **as_api(schedule)})

    @app.get("/api/weather/locations")
    def weather_locations():
        session, failure = settings_session()
        if failure:
            return failure
        try:
            results = search_locations(request.args.get("query"), request.args.get("country", "US"))
        except ValueError:
            return jsonify({"error": "Enter a ZIP/postal code or city and select a country."}), 400
        except Exception:
            return jsonify({"error": "Location search is unavailable. Try again shortly."}), 502
        return jsonify({"locations": results})

    @app.get("/api/weather")
    def get_weather_settings():
        session, failure = settings_session()
        if failure:
            return failure
        try:
            settings = load_weather_settings(app.config["WEATHER_SETTINGS_FILE"])
            cache = load_weather_cache(app.config["WEATHER_CACHE_FILE"])
        except (OSError, ValueError, json.JSONDecodeError):
            return jsonify({"error": "weather_unavailable"}), 500
        return jsonify(frame_weather_payload(settings, cache))

    @app.post("/api/weather")
    def update_weather_settings():
        session, failure = settings_session(write=True)
        if failure:
            return failure
        try:
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or "location" in payload:
                raise ValueError("invalid weather settings")
            previous = load_weather_settings(app.config["WEATHER_SETTINGS_FILE"])
            settings = replace(parse_weather_settings({**asdict(previous), **payload}), location=previous.location)
            if "locationId" in payload:
                identifier = payload["locationId"]
                if type(identifier) is not int:
                    raise ValueError("invalid location ID")
                if previous.location is None or identifier != previous.location["id"]:
                    settings = replace(settings, location=resolve_location(identifier))
                    if 'locationQuery' not in payload:settings=replace(settings,locationQuery='')
            with state.connect(app.config["DATABASE"]) as connection:
                connection.execute("BEGIN IMMEDIATE")
                targets = [Path(app.config["WEATHER_SETTINGS_FILE"]), Path(app.config["DISPLAY_SCHEDULE_FILE"])]
                snapshots = {path: json.loads(path.read_text(encoding="utf-8")) if path.exists() else None for path in targets}
                try:
                    timezone = linked_schedule_timezone(settings)
                    if timezone is not None:
                        schedule = load_schedule(app.config["DISPLAY_SCHEDULE_FILE"])
                        if schedule.timezone != timezone:
                            save_schedule(app.config["DISPLAY_SCHEDULE_FILE"], replace(schedule, timezone=timezone))
                    save_weather_settings(app.config["WEATHER_SETTINGS_FILE"], settings)
                except OSError:
                    for path, snapshot in snapshots.items():
                        if snapshot is None:
                            path.unlink(missing_ok=True)
                        else:
                            display_control.atomic_json(path, snapshot)
                    raise
            cache = load_weather_cache(app.config["WEATHER_CACHE_FILE"])
        except (ValueError, KeyError):
            return jsonify({"error": "invalid_weather_settings"}), 400
        except (OSError, json.JSONDecodeError):
            return jsonify({"error": "weather_write_failed"}), 500
        except Exception:
            return jsonify({"error": "Location lookup failed. Your previous location is unchanged."}), 502
        state.write_audit(
            app.config["DATABASE"],
            event="weather_settings_updated",
            result="success",
            credential_id=session["credential_id"],
            source_ip=client_ip(),
            detail=json.dumps(frame_weather_payload(settings, None), separators=(",", ":"), sort_keys=True),
        )
        try:
            refresh_widgets_if_active(app.config["FRAMEOS_FRAME_JSON"],base_url=app.config["FRAMEOS_BASE_URL"])
        except (FrameOSControlError,OSError,KeyError):pass
        return jsonify({"ok": True, **frame_weather_payload(settings, cache)})

    @app.post("/api/weather/refresh")
    def refresh_weather_now():
        session, failure = settings_session(write=True)
        if failure:
            return failure
        try:
            settings = load_weather_settings(app.config["WEATHER_SETTINGS_FILE"])
            weather = refresh_weather(app.config["WEATHER_CACHE_FILE"], settings)
        except Exception as exc:
            state.write_audit(
                app.config["DATABASE"],
                event="weather_refresh",
                result="failure",
                credential_id=session["credential_id"],
                source_ip=client_ip(),
                detail=type(exc).__name__,
            )
            return jsonify({"error": "weather_refresh_failed"}), 502
        state.write_audit(
            app.config["DATABASE"],
            event="weather_refresh",
            result="success",
            credential_id=session["credential_id"],
            source_ip=client_ip(),
            detail=str(weather.get("station") or ""),
        )
        return jsonify({"ok": True, **frame_weather_payload(settings, weather)})

    @app.post("/internal/weather/refresh")
    def internal_weather_refresh():
        if request.remote_addr not in {"127.0.0.1", "::1"} or request.headers.get("X-Forwarded-For"):
            return jsonify({"error": "not_found"}), 404
        try:
            settings = load_weather_settings(app.config["WEATHER_SETTINGS_FILE"])
            weather = refresh_weather(app.config["WEATHER_CACHE_FILE"], settings)
        except Exception:
            return jsonify({"error": "weather_refresh_failed"}), 503
        return jsonify({"ok": True, **frame_weather_payload(settings, weather)})

    @app.get("/internal/weather")
    def internal_weather():
        # FrameOS reaches the Gunicorn loopback listener directly. Caddy also
        # connects from loopback, but always supplies X-Forwarded-For; reject
        # that path so this endpoint is not exposed on the LAN-facing 5150 UI.
        if request.remote_addr not in {"127.0.0.1", "::1"} or request.headers.get("X-Forwarded-For"):
            return jsonify({"error": "not_found"}), 404
        try:
            settings = load_weather_settings(app.config["WEATHER_SETTINGS_FILE"])
            cache = load_weather_cache(app.config["WEATHER_CACHE_FILE"])
            payload = frame_weather_payload(settings, cache)
        except (OSError, ValueError, json.JSONDecodeError):
            payload = {"enabled": False, "corner": "lower-right", "weather": None}
        if app.config["NATIVE_CONTROLS"]:
            preferences = wifi_preferences()
            if preferences["mirror"]:
                payload["wifiStrength"] = {**preferences, **support.wifi_strength()}
        return jsonify(payload)

    @app.get("/api/devices")
    def devices():
        session, failure = auth_required()
        if failure:
            return failure
        rows = state.active_credentials(app.config["DATABASE"])
        return jsonify(
            {
                "devices": [
                    {
                        "credentialId": row["credential_id"],
                        "deviceName": row["device_name"],
                        "createdAt": row["created_at"],
                        "lastUsedAt": row["last_used_at"],
                        "backedUp": bool(row["backed_up"]),
                    }
                    for row in rows
                ]
            }
        )

    return app
