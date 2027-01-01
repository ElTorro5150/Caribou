#!/usr/bin/env python3
"""Build a deterministic, source-pinned Steve public Wi-Fi portal delivery.

This tool creates two files in a new output directory:
  * installer.py  - install_portal.py with exact source/payload pins
  * payload.zip   - public allowlisted portal source only

It never contacts Steve, installs files, changes networking, or reads private
configuration. The resulting files are still inert until an owner deliberately
copies them into a root-owned private directory on Steve and runs installer.py.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import zipfile
from io import BytesIO
from pathlib import Path

SOURCE_RE = re.compile(r"^[0-9a-f]{40}$")
PAYLOAD_SHA_LINE = "PAYLOAD_SHA256=''"
SOURCE_LINE = "SOURCE=''"

PORTAL_MODULES = (
    "renderer.py",
    "browser_policy.py",
    "proxy_transport.py",
    "browser_bridge.py",
    "display_sandbox.py",
    "display_exec.py",
    "physical_guard.py",
    "physical_probe.py",
    "controller_lease.py",
    "selected_session.py",
    "kernel_addresses.py",
    "wifi_dns.py",
    "broker_server.py",
    "broker_main.py",
    "broker_entry.py",
    "stable_manager.py",
    "handoff_state.py",
    "native_controller.py",
    "page_session.py",
    "session_display.py",
    "session_supervisor.py",
    "portal_flow.py",
)
PILOT_MODULES = ("network_transaction.py", "idle_timer.py", "display_ready.py")
RECOVERY_MODULES = ("chooser.py", "recovery_network.py", "reset_client.py")
RENDERER_SUBSET = ("renderer.py", "browser_policy.py", "proxy_transport.py", "browser_bridge.py")
CONNECTIVITY = b"[connectivity]\nuri=http://network-test.debian.org/nm\n"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_public_source(path: Path, limit: int = 256 * 1024) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"regular-source-file-required:{path}")
    value = path.read_bytes()
    if len(value) > limit:
        raise ValueError(f"bounded-source-file-required:{path}")
    return value


def infer_source(repo: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    source = result.stdout.strip()
    if not SOURCE_RE.fullmatch(source):
        raise ValueError("exact-git-source-required")
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    ).stdout
    if status.strip():
        raise ValueError("clean-tracked-tree-required")
    return source


def collect(repo: Path, source: str) -> dict[str, bytes]:
    if not SOURCE_RE.fullmatch(source):
        raise ValueError("exact-source-required")

    files: dict[str, bytes] = {}
    for name in PORTAL_MODULES:
        files[f"code/{name}"] = read_public_source(repo / "network-portal" / name)
    for name in PILOT_MODULES:
        files[f"code/{name}"] = read_public_source(repo / "network-pilot" / name)
    for name in RECOVERY_MODULES:
        files[f"code/{name}"] = read_public_source(repo / "network-recovery" / name)

    files["units/broker.service"] = read_public_source(
        repo / "network-portal" / "steve-portal-broker.service"
    )
    files["units/broker.socket"] = read_public_source(
        repo / "network-portal" / "steve-portal-broker.socket"
    )
    files["units/portal.conf"] = read_public_source(
        repo / "network-portal" / "portal-session.conf"
    )
    files["configuration/connectivity.conf"] = read_public_source(
        repo / "network-portal" / "portal-connectivity.conf"
    )
    if files["configuration/connectivity.conf"] != CONNECTIVITY:
        raise ValueError("exact-debian-connectivity-default-required")

    renderer = {
        "schema": 1,
        "source": source,
        "files": {
            name: digest(files[f"code/{name}"])
            for name in RENDERER_SUBSET
        },
    }
    files["code/renderer-files.json"] = (
        json.dumps(renderer, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")

    # Compile every Python file that will be installed before it is packaged.
    for name, value in files.items():
        if name.startswith("code/") and name.endswith(".py"):
            compile(value, name, "exec")

    return files


def zip_info(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | 0o600) << 16
    return info


def build_payload(files: dict[str, bytes], source: str) -> bytes:
    manifest = {
        "schema": 1,
        "source": source,
        "files": {name: digest(value) for name, value in sorted(files.items())},
    }
    manifest_bytes = (
        json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")

    buffer = BytesIO()
    with zipfile.ZipFile(
        buffer,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
        strict_timestamps=True,
    ) as archive:
        for name in sorted(files):
            archive.writestr(zip_info(name), files[name])
        archive.writestr(zip_info("manifest.json"), manifest_bytes)
    return buffer.getvalue()


def pin_installer(template: bytes, source: str, payload_sha256: str) -> bytes:
    text = template.decode("utf-8")
    if text.count(PAYLOAD_SHA_LINE) != 1 or text.count(SOURCE_LINE) != 1:
        raise ValueError("installer-template-pin-markers-changed")
    if not re.fullmatch(r"[0-9a-f]{64}", payload_sha256):
        raise ValueError("exact-payload-sha-required")
    text = text.replace(PAYLOAD_SHA_LINE, f"PAYLOAD_SHA256='{payload_sha256}'")
    text = text.replace(SOURCE_LINE, f"SOURCE='{source}'")
    value = text.encode("utf-8")
    compile(value, "installer.py", "exec")
    return value


def exclusive_write(path: Path, data: bytes, mode: int) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def build(repo: Path, output: Path, source: str) -> dict[str, object]:
    repo = repo.resolve(strict=True)
    if output.exists() or output.is_symlink():
        raise ValueError("fresh-output-directory-required")
    output.mkdir(mode=0o700)

    try:
        files = collect(repo, source)
        payload = build_payload(files, source)
        payload_sha = digest(payload)
        installer_template = read_public_source(
            repo / "network-portal" / "install_portal.py"
        )
        installer = pin_installer(installer_template, source, payload_sha)

        exclusive_write(output / "payload.zip", payload, 0o600)
        exclusive_write(output / "installer.py", installer, 0o700)

        result = {
            "schema": 1,
            "source": source,
            "payloadSha256": payload_sha,
            "payloadBytes": len(payload),
            "fileCount": len(files),
            "installerSha256": digest(installer),
        }
        exclusive_write(
            output / "BUILD.json",
            (json.dumps(result, sort_keys=True, indent=2) + "\n").encode("utf-8"),
            0o600,
        )
        return result
    except BaseException:
        # Remove only files this fresh builder directory could have created.
        for name in ("BUILD.json", "installer.py", "payload.zip"):
            (output / name).unlink(missing_ok=True)
        try:
            output.rmdir()
        except OSError:
            pass
        raise


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--repo",
        default=str(Path(__file__).resolve().parents[1]),
        help="clean source checkout",
    )
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--source",
        help="40-character source commit; defaults to clean checkout HEAD",
    )
    args = parser.parse_args()

    repo = Path(args.repo)
    source = args.source or infer_source(repo)
    result = build(repo, Path(args.output), source)
    print(json.dumps(result, sort_keys=True, indent=2))
    print("PASS: deterministic public portal delivery built; nothing installed or activated.")


if __name__ == "__main__":
    main()
