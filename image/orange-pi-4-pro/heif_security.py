"""Release policy for the private Orange Pi upload decoder, outside dpkg."""

import hashlib
import json
from pathlib import Path
import runpy


# Review DSA-6706-1 and subsequent advisories before updating these pins.
# The canonical manifest binds the ZIP, all binaries, licenses and origin.json
# to the same review even when an old bundle has its own matching manifest.
HEIF_VERSION = "1.23.7-2~deb13u1"
MANIFEST_SHA256 = "4bc3cbe64bf18461b92401c18036a997508035da436c1fc1b977d7224cb6bb38"
WRAPPER_SHA256 = "1ea403407c103f78bbbb6e69f816024b27dd8a2f8d646cb093caea519fac0a01"
PREFIX = "srv/frameos/tools/heif-modern-v1/"
WRAPPER = "srv/frameos/tools/heif-convert"
HEIF_PACKAGES = {"libheif1", "libheif-examples", "libheif-plugin-libde265"}
PACKAGES = HEIF_PACKAGES | {"libde265-0", "libsharpyuv0", "libwebp7", "libwebpmux3"}


def _manifest(data):
    spec = json.loads(data)
    if (not isinstance(spec, dict) or spec.get("board") != "orange-pi-4-pro"
            or spec.get("schema") != 1 or spec.get("version") != HEIF_VERSION):
        raise ValueError(f"Orange Pi HEIF requires reviewed version {HEIF_VERSION}")
    canonical = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(canonical).hexdigest() != MANIFEST_SHA256:
        raise ValueError("Unreviewed Orange Pi HEIF manifest")
    return spec


def _versions(files):
    packages = json.loads(files["origin.json"])["packages"]
    if not isinstance(packages, dict) or set(packages) != PACKAGES:
        raise ValueError("Unexpected HEIF package inventory")
    versions = {}
    for name, package in packages.items():
        version = package.get("version")
        if (package.get("architecture") != "arm64" or not isinstance(version, str)
                or not version or (name in HEIF_PACKAGES and version != HEIF_VERSION)):
            raise ValueError(f"Wrong HEIF package architecture or version for {name}")
        versions[name] = version
    for path, data in files.items():
        if path.startswith(("bin/", "lib/", "plugins/")):
            # ELF64, little endian, EM_AARCH64.
            if data[:6] != b"\x7fELF\x02\x01" or data[18:20] != b"\xb7\x00":
                raise ValueError(f"Expected ARM64 HEIF binary at {path}")
    return versions


def check_bundle(manifest_bytes, zip_bytes):
    """Validate the exact compressed input selected by the build controller."""
    spec = _manifest(manifest_bytes)
    validator = Path(__file__).resolve().parents[1] / "heif_bundle.py"
    payload = runpy.run_path(str(validator))["verified_payload"](spec, zip_bytes)
    return _versions({name.removeprefix(PREFIX): data for name, data in payload.items()})


def check_installed(manifest_bytes, fs):
    """Check the assembled system with verify-beta-image.py's Ext4 reader."""
    pins = _manifest(manifest_bytes)["files"]
    expected = set(pins) | {name.split("/")[0] for name in pins if "/" in name}
    found = {path[len(PREFIX):] for path in fs.paths if path.startswith(PREFIX)}
    if found != expected:
        raise ValueError("Unexpected installed HEIF file inventory")
    # Ext4.inventory descends only into directories. Ext4.content requires
    # regular files and never follows symlinks, including the launcher.
    if hashlib.sha256(fs.content("usr/bin/flock")).hexdigest() != "27b9fb0c1691e39498cefc4fe2fba863ef71fa13be1a86056ea8cff5fc06840a":
        raise ValueError("Unreviewed HEIF serialization helper")
    if hashlib.sha256(fs.content(WRAPPER)).hexdigest() != WRAPPER_SHA256:
        raise ValueError("Unreviewed HEIF launcher")
    files = {}
    for name, digest in pins.items():
        data = fs.content(PREFIX + name)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Installed HEIF checksum mismatch for {name}")
        files[name] = data
    return _versions(files)
