"""Install the verified ARM64 HEIF decoder in the uploader's private tools."""

import argparse
import json
import os
from pathlib import Path
import runpy
import stat
import tempfile


TOOLS = Path("srv/frameos/tools")
WRAPPER = TOOLS / "heif-convert"
BUNDLE = TOOLS / "heif-modern-v1"
DECODER = BUNDLE / "bin/heif-dec"
HERE = Path(__file__).resolve().parent


def ensure_directory(directory):
    directory.mkdir(mode=0o755, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError(f"Unsafe HEIF installation directory: {directory}")


def verify_installed(path, data, mode):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
            or stat.S_IMODE(info.st_mode) != mode or path.read_bytes() != data):
        raise ValueError(f"Unexpected existing HEIF component: {path}")


def install(root, archive):
    spec = json.loads((HERE / "heif-components.json").read_bytes())
    validate = runpy.run_path(str(HERE / "heif_bundle.py"))["verified_payload"]
    files = {Path(name): data for name, data in validate(spec, archive.read_bytes()).items()}
    wrapper = (HERE / "heif-convert").read_bytes()
    if not wrapper.startswith(b"#!/bin/sh\n"):
        raise ValueError("Invalid HEIF launcher")

    for path in reversed(TOOLS.parents):
        ensure_directory(root / path)
    ensure_directory(root / TOOLS)
    wrapper_target = root / WRAPPER
    if wrapper_target.exists() or wrapper_target.is_symlink():
        verify_installed(wrapper_target, wrapper, 0o755)

    with tempfile.TemporaryDirectory(prefix=".heif-install-", dir=root / TOOLS) as scratch:
        stage = Path(scratch)
        bundle_target = root / BUNDLE
        if bundle_target.exists() or bundle_target.is_symlink():
            ensure_directory(bundle_target)
            for name, data in files.items():
                ensure_directory(root / name.parent)
                verify_installed(root / name, data, 0o755 if name == DECODER else 0o644)
        else:
            for name, data in files.items():
                staged = stage / name.relative_to(TOOLS)
                staged.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                staged.write_bytes(data)
                staged.chmod(0o755 if name == DECODER else 0o644)
            os.rename(stage / BUNDLE.name, bundle_target)

        if not wrapper_target.exists():
            staged_wrapper = stage / WRAPPER.name
            staged_wrapper.write_bytes(wrapper)
            staged_wrapper.chmod(0o755)
            os.link(staged_wrapper, wrapper_target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("installation must run as root")
    os.umask(0o022)
    install(args.root.resolve(strict=True), args.archive)


if __name__ == "__main__":
    main()
