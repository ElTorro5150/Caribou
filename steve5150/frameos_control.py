from __future__ import annotations

import json
import math
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

SLIDESHOW_ID = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
MENU_ID = "4607bd7e-9825-5284-be7d-5e51f4815345"
QR_ID = "51505150-5150-4515-8515-515051505150"
SYSTEM_ID = "51505150-5150-4515-8515-53595354454d"
INTERVAL_ID = "51505150-5150-4515-8515-494e5452564c"
SCHEDULE_ID = "51505150-5150-4515-8515-534348454455"
STATUS_ID = "51505150-5150-4515-8515-535441545553"

ALLOWED_ORDERS = ("random", "alphabetical")

ALLOWED_INTERVALS = (15, 30, 60, 300, 900, 1200, 1800, 3600)
PROVISIONED_FRAME_JSON = Path(os.environ.get("STEVE5150_FRAMEOS_FRAME_JSON", "/srv/frameos/state/frameos/frame.json"))
RUNTIME_SCENES_JSON = Path(os.environ.get("STEVE5150_FRAMEOS_SCENES_JSON", "/srv/frameos/current/scenes.json"))

SCENE_NAMES = {
    SLIDESHOW_ID: "Slideshow",
    MENU_ID: "Main Menu",
    QR_ID: "Upload QR",
    SYSTEM_ID: "System",
    INTERVAL_ID: "Slideshow Interval",
    SCHEDULE_ID: "Display Schedule",
    STATUS_ID: "Status",
}


class FrameOSControlError(RuntimeError):
    pass


def _access_key(frame_json: str | Path) -> str:
    try:
        data = json.loads(Path(frame_json).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FrameOSControlError("FrameOS configuration is unavailable") from exc
    key = str(data.get("frameAccessKey") or "")
    if not key:
        raise FrameOSControlError("FrameOS access key is unavailable")
    return key


def _json_request(
    base_url: str,
    key: str,
    path: str,
    *,
    payload: dict[str, object] | None = None,
    timeout: float = 5.0,
) -> dict[str, object]:
    url = base_url.rstrip("/") + path + "?k=" + urllib.parse.quote(key)
    data = None
    method = "GET"
    headers: dict[str, str] = {}
    if payload is not None:
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        method = "POST"
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except Exception as exc:
        raise FrameOSControlError("FrameOS did not respond") from exc
    if not body:
        return {}
    try:
        decoded = json.loads(body)
    except json.JSONDecodeError:
        return {}
    return decoded if isinstance(decoded, dict) else {}


def get_frameos_status(
    frame_json: str | Path,
    *,
    base_url: str = "http://127.0.0.1:8787",
) -> dict[str, object]:
    key = _access_key(frame_json)
    data = _json_request(base_url, key, "/states")
    scene_id = str(data.get("sceneId") or "")
    states = data.get("states")
    if not isinstance(states, dict):
        states = {}
    slide = states.get(SLIDESHOW_ID)
    if not isinstance(slide, dict):
        slide = {}

    cycle = slide.get("cycleSeconds")
    try:
        numeric_cycle = float(cycle)
        interval = int(numeric_cycle)
        if numeric_cycle != interval or isinstance(cycle, bool):
            interval = None
    except (TypeError, ValueError, OverflowError):
        interval = None
    if interval not in ALLOWED_INTERVALS:
        interval = None

    try:
        refresh_interval = float(slide.get("refreshInterval"))
        if not math.isfinite(refresh_interval):
            refresh_interval = None
    except (TypeError, ValueError, OverflowError):
        refresh_interval = None

    # A role-bound field drives the engine's refresh pacing directly. The
    # swipe scene exposes cycleSeconds rather than a separate refresh state.
    if refresh_interval is None and interval is not None:
        try:
            # Provisioning separates private configuration from the active
            # runtime scenes. The field binding must come from that runtime,
            # rather than a nonexistent scenes file beside private frame.json.
            scene_path = RUNTIME_SCENES_JSON if Path(frame_json) == PROVISIONED_FRAME_JSON else Path(frame_json).with_name("scenes.json")
            scenes = json.loads(scene_path.read_text(encoding="utf-8"))
            if isinstance(scenes, list):
                for scene in scenes:
                    if not isinstance(scene, dict) or scene.get("id") != SLIDESHOW_ID:
                        continue
                    fields = scene.get("fields", [])
                    if isinstance(fields, list) and any(
                        isinstance(field, dict)
                        and field.get("name") == "cycleSeconds"
                        and field.get("role") == "refreshInterval"
                        for field in fields
                    ):
                        refresh_interval = interval
        except (OSError, ValueError):
            pass

    fade = slide.get("fadeSeconds")
    try:
        fade_seconds = float(fade)
        if not math.isfinite(fade_seconds):
            fade_seconds = None
    except (TypeError, ValueError, OverflowError):
        fade_seconds = None

    return {
        "sceneId": scene_id,
        "sceneName": SCENE_NAMES.get(scene_id, "Other"),
        "slideshowInterval": interval,
        "imageOrder": slide.get("imageOrder") if slide.get("imageOrder") in ALLOWED_ORDERS else None,
        "refreshInterval": refresh_interval,
        "fadeEnabled": fade_seconds > 0 if fade_seconds is not None else None,
    }


def set_slideshow_interval(
    frame_json: str | Path,
    seconds: int,
    *,
    base_url: str = "http://127.0.0.1:8787",
) -> dict[str, object]:
    return _set_slideshow_timing(frame_json, seconds, order=None, base_url=base_url, wait=True)


def set_slideshow_preferences(
    frame_json: str | Path,
    interval: int,
    order: str,
    *,
    base_url: str = "http://127.0.0.1:8787",
    wait: bool = True,
) -> dict[str, object]:
    """Send both preferences together, with optional confirmation of the rendered scene."""
    if not isinstance(order, str) or order not in ALLOWED_ORDERS:
        raise ValueError("unsupported photo order")
    return _set_slideshow_timing(frame_json, interval, order=order, base_url=base_url, wait=wait)


def _set_slideshow_timing(
    frame_json: str | Path,
    seconds: int,
    *,
    order: str | None,
    base_url: str,
    wait: bool,
) -> dict[str, object]:
    if type(seconds) is not int or seconds not in ALLOWED_INTERVALS:
        raise ValueError("unsupported slideshow interval")

    settings: dict[str, object] = {"cycleSeconds": seconds, "refreshInterval": seconds, "fadeSeconds": -1}
    if order is not None:
        settings.update(imageOrder=order, navCommand="hold")
    _json_request(
        base_url,
        _access_key(frame_json),
        "/event/setCurrentScene",
        payload={"sceneId": SLIDESHOW_ID, "state": settings},
    )
    if not wait:
        # A native touch handler must return before FrameOS can run its queued event.
        return {"slideshowInterval": seconds, "imageOrder": order}

    deadline = time.monotonic() + 3.0
    last: dict[str, object] = {}
    while time.monotonic() < deadline:
        last = get_frameos_status(frame_json, base_url=base_url)
        if (
            last.get("sceneId") == SLIDESHOW_ID
            and last.get("slideshowInterval") == seconds
            and last.get("refreshInterval") == seconds
            and last.get("fadeEnabled") is False
            and (order is None or last.get("imageOrder") == order)
        ):
            return last
        time.sleep(0.1)
    subject = "interval" if order is None else "preferences"
    raise FrameOSControlError(f"FrameOS did not confirm the slideshow {subject}")


def refresh_slideshow_if_active(
    frame_json: str | Path,
    *,
    base_url: str = "http://127.0.0.1:8787",
) -> dict[str, object]:
    """Re-render the slideshow after its photo library changes, but never
    pull Steve away from a menu or other active scene.
    """
    status = get_frameos_status(frame_json, base_url=base_url)
    if status.get("sceneId") != SLIDESHOW_ID:
        return status

    interval = int(status.get("slideshowInterval") or 300)
    if interval not in ALLOWED_INTERVALS:
        interval = 300
    key = _access_key(frame_json)
    _json_request(
        base_url,
        key,
        "/event/setCurrentScene",
        payload={
            "sceneId": SLIDESHOW_ID,
            "state": {
                "cycleSeconds": interval,
                "refreshInterval": interval,
                "fadeSeconds": -1,
            },
        },
    )
    return get_frameos_status(frame_json, base_url=base_url)


def set_slideshow_order(frame_json: str | Path, order: str, *, base_url: str = "http://127.0.0.1:8787") -> dict[str, object]:
    if not isinstance(order,str) or order not in ALLOWED_ORDERS:
        raise ValueError("unsupported photo order")
    before=get_frameos_status(frame_json,base_url=base_url)
    if before.get("slideshowInterval") is None:
        raise FrameOSControlError("Current slideshow settings unavailable")
    _json_request(base_url,_access_key(frame_json),"/event/setCurrentScene",payload={"sceneId":SLIDESHOW_ID,"state":{"imageOrder":order,"navCommand":"hold"}})
    deadline=time.monotonic()+3.0
    while time.monotonic()<deadline:
        current=get_frameos_status(frame_json,base_url=base_url)
        if current.get("sceneId")==SLIDESHOW_ID and current.get("imageOrder")==order:
            return current
        time.sleep(0.1)
    raise FrameOSControlError("FrameOS did not confirm the photo order")


def refresh_widgets_if_active(frame_json: str | Path, *, base_url: str = "http://127.0.0.1:8787") -> bool:
    """Refresh widgets while preserving the photo; never leave another scene."""
    if get_frameos_status(frame_json,base_url=base_url).get("sceneId")!=SLIDESHOW_ID:return False
    _json_request(base_url,_access_key(frame_json),"/event/setCurrentScene",payload={"sceneId":SLIDESHOW_ID,"state":{"navCommand":"hold"}})
    return True
