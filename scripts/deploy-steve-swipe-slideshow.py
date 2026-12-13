#!/usr/bin/env python3
"""Deploy Steve's swipe-navigation slideshow with rollback protection.

Only the slideshow JSON value is replaced. The deployment requires Steve to
already be showing the slideshow, snapshots the protected photo library,
restarts the existing FrameOS binary, and rolls back if the new scene cannot
render a real photo.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

SLIDESHOW_ID = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
REPO = Path(__file__).resolve().parents[1]
INSTALL_ROOT = Path("/srv/frameos")
ASSETS = Path("/srv/assets")
LOCK = INSTALL_ROOT / ".steve-swipe-scenes.lock"


def output(*args: str) -> str:
    return subprocess.check_output(args, text=True).strip()


def run(*args: str, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def assets_hash() -> str:
    spec = importlib.util.spec_from_file_location("stage_steve5150", REPO / "scripts/stage-steve5150.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.protected_snapshot()["assets_content_sha256"]


def frameos_pid() -> int:
    pid = int(output("systemctl", "show", "frameos.service", "-p", "MainPID", "--value") or "0")
    if pid <= 0:
        raise RuntimeError("FrameOS MainPID is invalid")
    return pid


def restart_frameos(expected_exe: Path) -> tuple[int, int]:
    old = frameos_pid()
    actual = Path(f"/proc/{old}/exe").resolve()
    if actual != expected_exe:
        raise RuntimeError(f"FrameOS executable mismatch: {actual} != {expected_exe}")
    os.kill(old, signal.SIGTERM)
    deadline = time.time() + 45
    while time.time() < deadline:
        try:
            active = output("systemctl", "is-active", "frameos.service")
            new = frameos_pid()
        except Exception:
            time.sleep(0.5)
            continue
        if active == "active" and new != old:
            if Path(f"/proc/{new}/exe").resolve() != expected_exe:
                raise RuntimeError("Restart followed a different FrameOS executable")
            time.sleep(2)
            return old, new
        time.sleep(0.5)
    raise RuntimeError("FrameOS did not restart cleanly within 45 seconds")


def atomic_replace(source: Path, destination: Path) -> None:
    temp = destination.with_name(destination.name + f".swipe-{os.getpid()}.tmp")
    shutil.copy2(source, temp)
    os.replace(temp, destination)


def access_key(frame_json: Path) -> str:
    cfg = json.loads(frame_json.read_text(encoding="utf-8"))
    key = str(cfg.get("frameAccessKey") or "")
    if not key:
        raise RuntimeError("frameAccessKey missing")
    return key


def states(frame_json: Path) -> dict:
    key = access_key(frame_json)
    url = "http://127.0.0.1:8787/states?k=" + urllib.parse.quote(key)
    with urllib.request.urlopen(url, timeout=5) as response:
        value = json.load(response)
    if not isinstance(value, dict):
        raise RuntimeError("FrameOS states response was not an object")
    return value


def image_sha256(frame_json: Path) -> tuple[str, int]:
    key = access_key(frame_json)
    url = "http://127.0.0.1:8787/image?k=" + urllib.parse.quote(key)
    with urllib.request.urlopen(url, timeout=5) as response:
        body = response.read()
        content_type = str(response.headers.get("Content-Type") or "")
    if not body or not content_type.startswith("image/"):
        raise RuntimeError(f"FrameOS image endpoint was invalid: type={content_type!r} bytes={len(body)}")
    return hashlib.sha256(body).hexdigest(), len(body)


def wait_for_swipe_scene(frame_json: Path, timeout: float = 20.0) -> dict:
    """Wait until the replacement slideshow is active and has rendered an image.

    /states deliberately exposes only PUBLIC scene fields. Swipe history,
    playlist, navCommand and currentFilename are private by design, so their
    absence from /states is expected and must never be treated as scene failure.
    """
    deadline = time.time() + timeout
    last = {}
    last_error = ""
    while time.time() < deadline:
        try:
            last = states(frame_json)
            if last.get("sceneId") != SLIDESHOW_ID:
                time.sleep(0.25)
                continue
            slide = (last.get("states") or {}).get(SLIDESHOW_ID) or {}
            cycle = float(slide.get("cycleSeconds", 0))
            fade = float(slide.get("fadeSeconds", -1))
            if cycle <= 0 or fade > 0:
                time.sleep(0.25)
                continue
            digest, size = image_sha256(frame_json)
            if digest and size > 0:
                return {
                    "states": last,
                    "imageSha256": digest,
                    "imageBytes": size,
                }
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(0.5)
    raise RuntimeError(
        f"Swipe slideshow did not become healthy within {timeout}s; "
        f"last_public_state={last} last_error={last_error}"
    )


def emit_swipe(frame_json: Path, direction: str) -> None:
    if direction == "left":
        start_x, end_x = 850, 150
    elif direction == "right":
        start_x, end_x = 150, 850
    else:
        raise ValueError(direction)
    key = access_key(frame_json)
    payload = {
        "direction": direction,
        "x": end_x,
        "y": 300,
        "startX": start_x,
        "startY": 300,
        "pointerId": 0,
        "pointerType": "touch",
    }
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    url = "http://127.0.0.1:8787/event/swipe?k=" + urllib.parse.quote(key)
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        response.read()


def wait_for_image_hash(
    frame_json: Path,
    *,
    previous: str | None = None,
    expected: str | None = None,
    timeout: float = 10.0,
) -> tuple[str, int]:
    deadline = time.time() + timeout
    last_hash = ""
    last_size = 0
    while time.time() < deadline:
        last_hash, last_size = image_sha256(frame_json)
        if expected is not None and last_hash == expected:
            return last_hash, last_size
        if previous is not None and last_hash != previous:
            return last_hash, last_size
        time.sleep(0.15)
    raise RuntimeError(
        f"Swipe navigation did not reach expected rendered image; "
        f"previous={previous!r} expected={expected!r} "
        f"last_hash={last_hash!r} last_size={last_size}"
    )


def verify_swipe_round_trip(frame_json: Path, initial: dict) -> None:
    """Verify the live scene through rendered pixels, not private state.

    FrameOS intentionally strips private scene fields from /states. The panel
    image is the user-visible contract we actually care about: left must change
    it, and right must return to the exact previous rendered frame.
    """
    before = str(initial.get("imageSha256") or "")
    before_size = int(initial.get("imageBytes") or 0)
    if not before or before_size <= 0:
        raise RuntimeError("Initial rendered image was unavailable")

    emit_swipe(frame_json, "left")
    after_left, left_size = wait_for_image_hash(frame_json, previous=before)
    if after_left == before:
        raise RuntimeError("Left swipe did not change the rendered photo")

    emit_swipe(frame_json, "right")
    after_right, right_size = wait_for_image_hash(frame_json, expected=before)
    if after_right != before:
        raise RuntimeError("Right swipe did not return to the previous rendered photo")

    print(f"image_before_sha256={before} bytes={before_size}")
    print(f"image_after_left_sha256={after_left} bytes={left_size}")
    print(f"image_after_right_sha256={after_right} bytes={right_size}")
    print("PASS: HTTP-injected left/right swipe round trip verified rendered pixels.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if pwd.getpwuid(os.getuid()).pw_name != "sonic":
        raise RuntimeError("This deployment must run as sonic")
    if output("uname", "-m") != "aarch64":
        raise RuntimeError("This deployment is intended only for Steve ARM64")
    if output("systemctl", "is-active", "frameos.service") != "active":
        raise RuntimeError("FrameOS must be active")
    if output("systemctl", "show", "frameos.service", "-p", "User", "--value") != "sonic":
        raise RuntimeError("FrameOS service account changed")

    release = Path("/srv/frameos/current").resolve(strict=True)
    scenes = release / "scenes.json"
    frame_json = release / "frame.json"
    executable = release / "frameos"
    if not scenes.is_file() or not frame_json.is_file() or not executable.is_file():
        raise RuntimeError("Current FrameOS release is incomplete")

    current_state = states(frame_json)
    if current_state.get("sceneId") != SLIDESHOW_ID:
        raise RuntimeError(f"Expected live slideshow before deployment, got {current_state.get('sceneId')}")

    lock_path = Path("/mnt/frameos/experiments/.steve-swipe-scenes.lock") if args.dry_run else LOCK
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.touch(exist_ok=True)

    with lock_path.open("r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

        before_assets = assets_hash()
        before_scenes_hash = hashlib.sha256(scenes.read_bytes()).hexdigest()

        with tempfile.TemporaryDirectory(prefix="s5150-swipe-", dir="/mnt/frameos/experiments") as tmp_name:
            tmp = Path(tmp_name)
            rollback = tmp / "scenes.rollback.json"
            candidate = tmp / "scenes.candidate.json"
            shutil.copy2(scenes, rollback)

            run(sys.executable, str(REPO / "scripts/validate-steve-swipe-scene.py"))
            run(
                sys.executable,
                str(REPO / "scripts/merge-steve-swipe-slideshow.py"),
                str(rollback),
                str(candidate),
            )

            print(f"release={release}")
            print(f"current_scenes_sha256={before_scenes_hash}")
            print(f"candidate_scenes_sha256={hashlib.sha256(candidate.read_bytes()).hexdigest()}")
            print(f"assets_sha256={before_assets}")

            if args.dry_run:
                if assets_hash() != before_assets:
                    raise RuntimeError("Photo library changed during swipe dry-run")
                if hashlib.sha256(scenes.read_bytes()).hexdigest() != before_scenes_hash:
                    raise RuntimeError("scenes.json changed during swipe dry-run")
                print("PASS: swipe dry-run changed neither scenes nor photos.")
                return

            permanent_backup = release / "scenes.json.pre-s5150-swipe-v1"
            if permanent_backup.is_symlink():
                raise RuntimeError("Refusing symlinked swipe backup")
            if not permanent_backup.exists():
                shutil.copy2(scenes, permanent_backup)
                print(f"created_backup={permanent_backup}")

            installed = False
            try:
                atomic_replace(candidate, scenes)
                installed = True
                old_pid, new_pid = restart_frameos(executable)
                print(f"frameos_restart={old_pid}->{new_pid}")

                healthy = wait_for_swipe_scene(frame_json)
                public_state = healthy["states"]
                slide = (public_state.get("states") or {}).get(SLIDESHOW_ID) or {}
                if float(slide.get("fadeSeconds", -1)) > 0:
                    raise RuntimeError("Fade unexpectedly enabled in swipe scene")
                cycle = float(slide.get("cycleSeconds", 0))
                if cycle not in {15, 30, 60, 300, 900, 1200, 1800, 3600}:
                    raise RuntimeError(f"Unexpected slideshow interval after swipe install: {cycle}")

                if assets_hash() != before_assets:
                    raise RuntimeError("Photo-library hash changed during swipe deployment")

                print(f"cycle_seconds={cycle}")
                print(f"initial_image_sha256={healthy['imageSha256']}")
                print(f"initial_image_bytes={healthy['imageBytes']}")
                print("private_navigation_state=hidden_by_FrameOS_as_designed")
                verify_swipe_round_trip(frame_json, healthy)

                if assets_hash() != before_assets:
                    raise RuntimeError("Photo-library hash changed during swipe verification")

                print(f"installed_scenes_sha256={hashlib.sha256(scenes.read_bytes()).hexdigest()}")
                print("PASS: swipe slideshow installed, rendered a protected photo, and passed next/previous navigation.")
            except Exception:
                if installed:
                    print("ROLLBACK: restoring immediately previous scenes.json", file=sys.stderr)
                    atomic_replace(rollback, scenes)
                    try:
                        restart_frameos(executable)
                    except Exception as restart_error:
                        print(f"ROLLBACK RESTART ERROR: {restart_error}", file=sys.stderr)
                raise


if __name__ == "__main__":
    main()
