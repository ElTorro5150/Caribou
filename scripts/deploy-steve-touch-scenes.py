#!/usr/bin/env python3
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

SLIDESHOW_ID = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
MENU_ID = "4607bd7e-9825-5284-be7d-5e51f4815345"
QR_ID = "51505150-5150-4515-8515-515051505150"
SYSTEM_ID = "51505150-5150-4515-8515-53595354454d"
INTERVAL_ID = "51505150-5150-4515-8515-494e5452564c"
SCHEDULE_ID = "51505150-5150-4515-8515-534348454455"
STABLE_SCENE_IDS = {SLIDESHOW_ID, MENU_ID, QR_ID, SYSTEM_ID, INTERVAL_ID, SCHEDULE_ID}
REPO = Path(__file__).resolve().parents[1]
INSTALL_ROOT = Path("/srv/frameos")
ASSETS = Path("/srv/assets")
LOCK = INSTALL_ROOT / ".steve-touch-scenes.lock"


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def assets_hash():
    spec = importlib.util.spec_from_file_location("stage_steve5150", REPO / "scripts/stage-steve5150.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.protected_snapshot()["assets_content_sha256"]


def read_state(frame_json):
    config = json.loads(frame_json.read_text())
    key = config.get("frameAccessKey", "")
    if not key:
        raise RuntimeError("frameAccessKey missing from frame.json")
    result = subprocess.run(
        ["curl", "-fsS", "--noproxy", "*", "--max-time", "5",
         f"http://127.0.0.1:8787/state?k={key}"],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        raise RuntimeError(f"FrameOS state request failed: {result.stderr.strip()}")
    return json.loads(result.stdout)


def frameos_pid():
    value = output("systemctl", "show", "frameos.service", "-p", "MainPID", "--value")
    pid = int(value or "0")
    if pid <= 0:
        raise RuntimeError("FrameOS MainPID is not valid")
    return pid


def restart_frameos(expected_exe):
    old = frameos_pid()
    actual_exe = Path(f"/proc/{old}/exe").resolve()
    if actual_exe != expected_exe:
        raise RuntimeError(f"FrameOS executable mismatch: {actual_exe} != {expected_exe}")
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
            new_exe = Path(f"/proc/{new}/exe").resolve()
            if new_exe != expected_exe:
                raise RuntimeError(f"Restart followed wrong executable: {new_exe}")
            time.sleep(2)
            return old, new
        time.sleep(0.5)
    raise RuntimeError("FrameOS did not restart cleanly within 45 seconds")


def atomic_replace(source, destination):
    temp = destination.with_name(destination.name + f".s5150-{os.getpid()}.tmp")
    shutil.copy2(source, temp)
    os.replace(temp, destination)


def build_candidate(current, candidate):
    run(
        sys.executable,
        str(REPO / "scripts/merge-steve-touch-scenes.py"),
        str(current),
        str(candidate),
    )
    run(
        sys.executable,
        str(REPO / "scripts/validate-steve-touch-bundle.py"),
        "--allow-extra-scenes",
        str(candidate),
    )


def main():
    parser = argparse.ArgumentParser(description="Deploy the validated Steve touchscreen scene bundle without sudo.")
    parser.add_argument("--dry-run", action="store_true", help="Build and validate only; never replace scenes.json.")
    args = parser.parse_args()

    if pwd.getpwuid(os.getuid()).pw_name != "sonic":
        raise RuntimeError("This deployment must run as the existing sonic account.")
    if output("uname", "-m") != "aarch64":
        raise RuntimeError("This deployment is intended only for Steve ARM64.")
    if output("systemctl", "is-active", "frameos.service") != "active":
        raise RuntimeError("FrameOS must be active before touchscreen deployment.")
    if output("systemctl", "show", "frameos.service", "-p", "User", "--value") != "sonic":
        raise RuntimeError("FrameOS service account changed; review before deployment.")

    release = Path("/srv/frameos/current").resolve(strict=True)
    scenes = release / "scenes.json"
    frame_json = release / "frame.json"
    executable = release / "frameos"
    if not scenes.is_file() or not frame_json.is_file() or not executable.is_file():
        raise RuntimeError("Current FrameOS release is incomplete.")

    lock_path = Path("/mnt/frameos/experiments/.steve-touch-scenes.lock") if args.dry_run else LOCK
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.touch(exist_ok=True)
    with lock_path.open("r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

        state_before = read_state(frame_json)
        active_scene = state_before.get("sceneId")
        if args.dry_run:
            if active_scene not in STABLE_SCENE_IDS:
                raise RuntimeError(f"Unexpected active scene during dry run: {active_scene}")
        elif active_scene != SLIDESHOW_ID:
            raise RuntimeError(f"Expected slideshow to be active before deployment, got {active_scene}")

        before_assets = assets_hash()
        before_scenes_hash = hashlib.sha256(scenes.read_bytes()).hexdigest()

        with tempfile.TemporaryDirectory(prefix="s5150-touch-", dir="/mnt/frameos/experiments") as tmp_name:
            tmp = Path(tmp_name)
            rollback = tmp / "scenes.rollback.json"
            candidate = tmp / "scenes.candidate.json"
            shutil.copy2(scenes, rollback)
            build_candidate(rollback, candidate)

            print(f"release={release}")
            print(f"current_scenes_sha256={before_scenes_hash}")
            print(f"candidate_scenes_sha256={hashlib.sha256(candidate.read_bytes()).hexdigest()}")
            print(f"assets_sha256={before_assets}")

            if args.dry_run:
                after_assets = assets_hash()
                after_scenes_hash = hashlib.sha256(scenes.read_bytes()).hexdigest()
                if after_assets != before_assets or after_scenes_hash != before_scenes_hash:
                    raise RuntimeError("Dry-run preservation check failed.")
                print("PASS: dry run built a candidate without modifying FrameOS or photos.")
                return

            original_backup = release / "scenes.json.pre-s5150-touch"
            if not original_backup.exists():
                shutil.copy2(scenes, original_backup)
                print(f"created_original_backup={original_backup}")
            elif original_backup.is_symlink():
                raise RuntimeError("Refusing symlinked original scene backup.")

            installed = False
            try:
                atomic_replace(candidate, scenes)
                installed = True
                old_pid, new_pid = restart_frameos(executable)
                print(f"frameos_restart={old_pid}->{new_pid}")

                if output("systemctl", "is-active", "frameos.service") != "active":
                    raise RuntimeError("FrameOS is not active after touchscreen scene install.")
                state_after = read_state(frame_json)
                if state_after.get("sceneId") != SLIDESHOW_ID:
                    raise RuntimeError(f"Active scene changed unexpectedly: {state_after.get('sceneId')}")

                after_assets = assets_hash()
                if after_assets != before_assets:
                    raise RuntimeError("Photo-library hash changed during scene deployment.")

                print(f"installed_scenes_sha256={hashlib.sha256(scenes.read_bytes()).hexdigest()}")
                print("PASS: touchscreen scenes installed; FrameOS and protected photo library are healthy.")
            except Exception:
                if installed:
                    print("ROLLBACK: restoring the immediately previous scenes.json", file=sys.stderr)
                    atomic_replace(rollback, scenes)
                    try:
                        restart_frameos(executable)
                    except Exception as restart_error:
                        print(f"ROLLBACK RESTART ERROR: {restart_error}", file=sys.stderr)
                raise


if __name__ == "__main__":
    main()
