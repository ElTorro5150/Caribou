"""Exchange the private HEIF bundle on an isolated Beta 3 root, never a live frame.

Run before changing build-version. Both reviewed ZIPs stay outside the root.
Rollback restores the vulnerable decoder for offline recovery only. Rebuild
the pristine reset seed separately with the normal clean installer.
"""
import argparse
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import stat
import sys
import zipfile

HERE = Path(__file__).resolve().parent
POLICY = runpy.run_path(str(HERE / "heif_security.py"))
PRIOR_ZIP = "3fa293af52e24e5d9616476a5c244df4621bb8c73d79ead4ae9030b07551a67d"
BUILD = b"Caribou Beta v2.0.0-Beta3\n"
TOOLS = Path("srv/frameos/tools")
BUNDLE = Path(POLICY["PREFIX"]).name
STAGE = ".heif-upgrade"
LAUNCHER = Path(POLICY["WRAPPER"]).name


def load_inputs(root, prior, patched):
    def read(path):
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_size > 2 * 1024 * 1024
                or path.resolve(strict=True).is_relative_to(root)):
            raise ValueError("Expected a separate pinned HEIF archive")
        return path.read_bytes()

    before, after = read(prior), read(patched)
    if hashlib.sha256(before).hexdigest() != PRIOR_ZIP:
        raise ValueError("Unrecognized Beta 3 rollback archive")
    manifest = (HERE / "heif-components.json").read_bytes()
    POLICY["check_bundle"](manifest, after)
    names = json.loads(manifest)["files"]

    def unpack(data):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sorted(z.namelist()) != sorted(names):
                raise ValueError("HEIF inventory changed, review the upgrade")
            return {name: z.read(name) for name in names}
    return unpack(before), unpack(after)


def permissions(info, mode):
    if info.st_uid != 0 or (info.st_mode & 0o022 if mode is None
                            else stat.S_IMODE(info.st_mode) != mode):
        raise ValueError("Unexpected HEIF ownership or permissions")


def directory(path, device):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_dev != device or path.is_mount():
        raise ValueError(f"Unsafe or mounted directory {path}")
    permissions(info, None)


def content(path, device, mode, size):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_dev != device or info.st_size > size):
        raise ValueError(f"Unexpected file {path}")
    permissions(info, mode)
    return path.read_bytes()


def file_mode(name):
    return 0o755 if name == "bin/heif-dec" else 0o644


def verify_tree(path, device, files):
    directory(path, device)
    # The reviewed layout has only one level of subdirectories.
    folders = {name.split("/")[0] for name in files if "/" in name}
    expected = folders | {name for name in files if "/" not in name}
    if {p.name for p in path.iterdir()} != expected:
        raise ValueError("Unexpected HEIF directory inventory")
    for folder in folders:
        directory(path / folder, device)
        found = {folder + "/" + p.name for p in (path / folder).iterdir()}
        if found != {name for name in files if name.startswith(folder + "/")}:
            raise ValueError("Unexpected HEIF component inventory")
    for name, data in files.items():
        if content(path / name, device, file_mode(name), len(data)) != data:
            raise ValueError(f"Unexpected HEIF bytes in {name}")


def target(root):
    if (not root.is_absolute() or root.resolve(strict=True) != root
            or root == Path(root.anchor) or root.samefile("/")):
        raise ValueError("Expected the absolute path of an offline root")
    info = root.lstat()
    permissions(info, None)
    device = info.st_dev
    for name in ("etc", "etc/steveos", "srv", "srv/frameos", TOOLS):
        directory(root / name, device)
    tools = root / TOOLS
    live = Path("/") / TOOLS
    if live.exists() and tools.samefile(live):
        raise ValueError("Refusing the live decoder")
    marker = content(root / "etc/steveos/build-version", device, None, 128)
    if marker != BUILD:
        raise ValueError("Expected a Beta 3 root before version change")
    wrapper = content(tools / LAUNCHER, device, 0o755, 4096)
    if hashlib.sha256(wrapper).hexdigest() != POLICY["WRAPPER_SHA256"]:
        raise ValueError("Unreviewed HEIF launcher")
    return tools, device


def sync_directory(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def exchange(left, right):
    # renameat2(RENAME_EXCHANGE) never exposes an absent or mixed directory.
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(left), -100, os.fsencode(right), 2):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def remove_stage(stage, files):
    # Only remove our exact component names. Never recurse over unknown data.
    for name in files:
        (stage / name).unlink(missing_ok=True)
    for parent in {Path(name).parent for name in files if "/" in name}:
        folder = stage / parent
        if folder.exists():
            folder.rmdir()
    stage.rmdir()


def change(root, prior, patched, action):
    if action not in ("upgrade", "rollback"):
        raise ValueError("Unknown HEIF action")
    tools, device = target(root)
    old, new = load_inputs(root, prior, patched)
    if action == "rollback":
        old, new = new, old
    current, stage = tools / BUNDLE, tools / STAGE
    verify_tree(current, device, old)
    # Exclusive mkdir doubles as an interlock. Quarantine an interrupted root
    # for inspection rather than silently overwriting its pending directory.
    stage.mkdir(mode=0o700)
    try:
        for name, data in new.items():
            path = stage / name
            path.parent.mkdir(mode=0o755, exist_ok=True)
            with path.open("xb") as output:
                output.write(data)
                output.flush()
                path.chmod(file_mode(name))
                os.fsync(output.fileno())
        stage.chmod(0o755)
        for folder in {Path(name).parent for name in new if "/" in name}:
            sync_directory(stage / folder)
        sync_directory(stage)
        sync_directory(tools)
        verify_tree(stage, device, new)
        verify_tree(current, device, old)
        exchange(current, stage)
    except Exception:
        remove_stage(stage, new)
        raise
    try:
        sync_directory(tools)
        verify_tree(current, device, new)
        verify_tree(stage, device, old)
    except Exception:
        exchange(current, stage)
        sync_directory(tools)
        verify_tree(current, device, old)
        remove_stage(stage, new)
        sync_directory(tools)
        raise
    remove_stage(stage, old)
    sync_directory(tools)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("upgrade", "rollback"))
    parser.add_argument("root", type=Path)
    parser.add_argument("prior", type=Path)
    parser.add_argument("patched", type=Path)
    args = parser.parse_args()
    if sys.platform != "linux" or os.geteuid() != 0:
        parser.error("Requires an isolated Linux builder running as root")
    os.umask(0o022)
    change(args.root, args.prior, args.patched, args.action)
    print("HEIF_UPGRADE=VERIFIED" if args.action == "upgrade"
          else "HEIF_ROLLBACK=VERIFIED_OFFLINE_ONLY")


if __name__ == "__main__":
    main()
