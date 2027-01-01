"""Install only the ten approved, metadata-free cowbell quotes on the factory root."""
import hashlib
import os
from pathlib import Path
import runpy
import stat
import struct
import sys

SOURCE = Path(__file__).resolve().parent
TARGET = "usr/local/share/caribou/cowbell"
QUOTES = tuple(f"quote-{i:02d}.wav" for i in range(1, 11))
MANIFEST_SHA256 = "ca848fe31f5033272aa08bf303e21a2d7384edcc95f51f12c19f466bef922fca"
MAX_BYTES = 44 + 60 * 48_000 * 2


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_source(name):
    path = SOURCE / name
    require(path.resolve() == path and path.is_file() and path.stat().st_size <= MAX_BYTES,
            "Unsafe cowbell input " + name)
    return path.read_bytes()


def manifest():
    data = read_source("SHA256SUMS").replace(b"\r\n", b"\n")
    require(hashlib.sha256(data).hexdigest() == MANIFEST_SHA256, "Unapproved cowbell manifest")
    pins = dict((name, digest) for digest, name in
                (line.split("  ") for line in data.decode("ascii").splitlines()))
    require(tuple(pins) == QUOTES and len(set(pins.values())) == len(QUOTES),
            "Expected ten different cowbell quotes")
    return data, pins


def check_clip(name, data, digest):
    size = len(data) - 44
    require(0 < size <= MAX_BYTES - 44 and size % 2 == 0, "Invalid cowbell length " + name)
    # The approved exports use one PCM data chunk, without metadata or other chunks.
    header = struct.pack("<4sI8sIHHIIHH4sI", b"RIFF", size + 36, b"WAVEfmt ", 16,
                         1, 1, 48000, 96000, 2, 16, b"data", size)
    require(data.startswith(header) and hashlib.sha256(data).hexdigest() == digest,
            "Unexpected cowbell recording " + name)


def payload():
    sums, pins = manifest()
    files = {"stage.py": read_source("stage.py").replace(b"\r\n", b"\n"), "SHA256SUMS": sums}
    # Never discover or package arbitrary owner recordings from a build machine.
    for name, digest in pins.items():
        data = read_source(name)
        check_clip(name, data, digest)
        files[name] = data
    return files


def safe(path, expected):
    info = path.lstat()
    require(path.resolve() == path and info.st_mode == expected and info.st_uid == info.st_gid == 0
            and (stat.S_ISDIR(expected) or info.st_nlink == 1 and info.st_size <= MAX_BYTES),
            "Unsafe factory cowbell path " + str(path))


def stage(root, install):
    require(os.name == "posix" and root.is_absolute() and root != Path("/")
            and root.resolve(strict=True) == root and root.is_mount(), "Expected mounted offline system")
    runpy.run_path(str(SOURCE.parent / "release-version.py"))["check"](root)
    require((root / "var/lib/steveos-first-run/pending").is_file()
            and not (root / "var/lib/steveos/owner-ready").exists(), "Expected an unprovisioned image")
    target = root / TARGET
    require(target.resolve() == target, "Unexpected cowbell directory link")
    if install:
        files = payload()
        # Ensure newly created share directories remain traversable under umask 077.
        for directory in (target.parent.parent, target.parent):
            if not directory.exists():
                directory.mkdir()
                os.chown(directory, 0, 0)
                directory.chmod(0o755)
        # A new directory prevents any donor clips or links from entering the release.
        target.mkdir(mode=0o755)
        os.chown(target, 0, 0)
        target.chmod(0o755)
        for name in QUOTES:
            with (target / name).open("xb") as f:
                f.write(files[name])
                os.fchown(f.fileno(), 0, 0)
                os.fchmod(f.fileno(), 0o644)
    for directory in target.parents:
        if directory == root:
            break
        mode = directory.lstat().st_mode
        require(stat.S_ISDIR(mode) and mode & stat.S_IXOTH,
                "Cowbell player cannot traverse " + str(directory))
    safe(target, stat.S_IFDIR | 0o755)
    require({p.name for p in target.iterdir()} == set(QUOTES), "Unexpected cowbell inventory")
    for name, digest in manifest()[1].items():
        path = target / name
        safe(path, stat.S_IFREG | 0o644)
        check_clip(name, path.read_bytes(), digest)
    print("CARIBOU_COWBELL_QUOTES=PASS", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("install", "verify"):
        raise SystemExit("Expected install SYSTEM or verify SYSTEM.")
    stage(Path(sys.argv[2]), sys.argv[1] == "install")
