"""Transfer owner photos through private factory-reset staging on Linux."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat


PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png", ".heic", ".heif"}
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
MANIFEST = "manifest.json"
PAYLOAD = "photos"
TEMPORARY = re.compile(r"\.reset-photo-[0-9a-f]{24}")
MAX_FILES = 50_000
MAX_DEPTH = 32
MAX_MANIFEST = 32 * 1024**2
BLOCK_SIZE = 1024**2


def _name_allowed(name):
    return (
        bool(name) and not name.startswith(".") and "\\" not in name
        and all(ord(char) >= 32 and ord(char) != 127 for char in name)
        and len(os.fsencode(name)) <= 255
    )


def _is_photo(name):
    return Path(name).suffix.lower() in PHOTO_SUFFIXES


@contextmanager
def _directory(path):
    path = Path(path).absolute()
    if ".." in path.parts:
        raise ValueError("Photo root must not contain parent traversal")
    fd = os.open("/", DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _child_directory(root, parts, *, create=False, uid=None, gid=None):
    fd = os.dup(root)
    device = os.fstat(root).st_dev
    try:
        for name in parts:
            added = False
            if create:
                try:
                    os.mkdir(name, mode=0o700, dir_fd=fd)
                    added = True
                except FileExistsError:
                    pass
            child = os.open(name, DIRECTORY, dir_fd=fd)
            parent, fd = fd, child
            try:
                if os.fstat(fd).st_dev != device:
                    raise ValueError("Photo directory crosses a filesystem boundary")
                if added:
                    if uid is not None or gid is not None:
                        os.fchown(fd, -1 if uid is None else uid, -1 if gid is None else gid)
                    os.fsync(fd)
                    os.fsync(parent)
            finally:
                os.close(parent)
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _private_staging(path):
    with _directory(path) as fd:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("Factory-reset staging must be a private directory owned by the worker")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd


def _separate(a, b):
    left, right = (Path(p).absolute() for p in (a, b))
    if left == right or left in right.parents or right in left.parents:
        raise ValueError("Photo and staging roots must not overlap")


def _entries(fd, *, strict, prefix=()):
    device = os.fstat(fd).st_dev

    def walk(current, parents):
        with os.scandir(current) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                mode = info.st_mode
                if info.st_dev != device or not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                    raise ValueError("Photo tree contains a link, special file, or foreign filesystem")
                if stat.S_ISREG(mode) and info.st_nlink != 1:
                    raise ValueError("Photo tree contains a hard link")
                if entry.name.startswith("."):
                    if strict:
                        raise ValueError("Hidden file in staged photos")
                    continue
                if not _name_allowed(entry.name):
                    raise ValueError("Unexpected photo entry name")
                relative = (*parents, entry.name)
                if len(relative) > MAX_DEPTH:
                    raise ValueError("Photo directory depth limit exceeded")
                if stat.S_ISDIR(mode):
                    with _child_directory(current, (entry.name,)) as child:
                        yield from walk(child, relative)
                elif _is_photo(entry.name):
                    yield current, relative
                elif strict:
                    raise ValueError("Unexpected file in staged photos")

    yield from walk(fd, prefix)


@contextmanager
def _regular(fd, name):
    with os.fdopen(os.open(name, FILE, dir_fd=fd), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_dev != os.fstat(fd).st_dev:
            raise ValueError("Expected a regular photo with one link")
        yield stream


def _identity(stream):
    info = os.fstat(stream.fileno())
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _digest(parent, name, output=None):
    sha = hashlib.sha256()
    size = 0
    with _regular(parent, name) as stream:
        before = _identity(stream)
        for block in iter(lambda: stream.read(BLOCK_SIZE), b""):
            # FrameOS #1041. The renderer selects QOI by signature even on renamed files.
            if size == 0 and block.startswith(b"qoif"):
                raise ValueError("Unsupported QOI photo in reset staging")
            if output is not None:
                output.write(block)
            sha.update(block)
            size += len(block)
        if before != _identity(stream) or size != before[0]:
            raise ValueError("Photo changed during copy")
    return size, sha.hexdigest()


@contextmanager
def _atomic_file(parent, name, *, uid=None, gid=None):
    temporary = ".reset-photo-" + secrets.token_hex(12)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            if uid is not None or gid is not None:
                os.fchown(stream.fileno(), -1 if uid is None else uid, -1 if gid is None else gid)
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)
    finally:
        try:
            os.unlink(temporary, dir_fd=parent)
        except FileNotFoundError:
            pass


def _discard_interrupted_files(fd, *, depth=0, recurse=True):
    if depth > MAX_DEPTH:
        raise ValueError('Photo directory depth limit exceeded')
    device = os.fstat(fd).st_dev
    with os.scandir(fd) as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if TEMPORARY.fullmatch(entry.name):
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_dev != device:
                    raise ValueError("Unexpected reset temporary file")
                os.unlink(entry.name, dir_fd=fd)
            elif recurse and stat.S_ISDIR(info.st_mode) and not entry.name.startswith("."):
                with _child_directory(fd, (entry.name,)) as child:
                    _discard_interrupted_files(child, depth=depth + 1)


def _load_manifest(staging):
    with _regular(staging, MANIFEST) as stream:
        raw = stream.read(MAX_MANIFEST + 1)
    if len(raw) > MAX_MANIFEST:
        raise ValueError("Staged photo manifest is too large")
    manifest = json.loads(raw)
    if not isinstance(manifest, dict) or set(manifest) != {"version", "files"} or type(manifest["version"]) is not int or manifest["version"] != 1:
        raise ValueError("Unknown staged photo manifest")
    files = manifest["files"]
    if not isinstance(files, list) or len(files) > MAX_FILES:
        raise ValueError("Invalid staged photo list")
    expected = {}
    for entry in files:
        if not isinstance(entry, dict) or set(entry) != {"path", "bytes", "sha256"}:
            raise ValueError("Invalid staged photo record")
        path, size, sha = entry["path"], entry["bytes"], entry["sha256"]
        if not isinstance(path, str) or type(size) is not int or size < 0 or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise ValueError("Invalid staged photo metadata")
        parts = tuple(path.split("/"))
        if len(parts) > MAX_DEPTH or not all(_name_allowed(part) for part in parts) or not _is_photo(parts[-1]) or parts in expected:
            raise ValueError("Invalid or duplicate staged photo path")
        expected[parts] = (size, sha)
    return expected


def _verify(payload, expected):
    remaining = set(expected)
    for parent, parts in _entries(payload, strict=True):
        if parts not in remaining or _digest(parent, parts[-1]) != expected[parts]:
            raise ValueError("Staged photo size or checksum mismatch")
        remaining.remove(parts)
    if remaining:
        raise ValueError("Staged photos are missing")


def verify_staged_photos(staging):
    """Check all recorded photos and return their count before resetting the old root."""
    with _private_staging(staging) as root:
        expected = _load_manifest(root)
        with _child_directory(root, (PAYLOAD,)) as payload:
            _verify(payload, expected)
        return len(expected)


def stage_photos(source, staging):
    """Copy a quiesced photo tree, retaining its relative paths and SHA-256 hashes."""
    _separate(source, staging)
    with _private_staging(staging) as root:
        try:
            expected = _load_manifest(root)
        except FileNotFoundError:
            _discard_interrupted_files(root, recurse=False)
        else:
            with _child_directory(root, (PAYLOAD,)) as payload:
                _verify(payload, expected)
            return len(expected)
        with _directory(source) as original, _child_directory(root, (PAYLOAD,), create=True) as payload:
            _discard_interrupted_files(payload)
            expected = {}
            for parent, parts in _entries(original, strict=False):
                if len(expected) >= MAX_FILES:
                    raise ValueError("Photo count limit exceeded")
                with _child_directory(payload, parts[:-1], create=True) as destination:
                    try:
                        seen = _digest(destination, parts[-1])
                    except FileNotFoundError:
                        with _atomic_file(destination, parts[-1]) as output:
                            seen = _digest(parent, parts[-1], output)
                    else:
                        if seen != _digest(parent, parts[-1]):
                            raise ValueError("Source photo differs from interrupted staging copy")
                    expected[parts] = seen
            _verify(payload, expected)
        files = [{"path": "/".join(parts), "bytes": size, "sha256": sha}
                 for parts, (size, sha) in sorted(expected.items())]
        manifest = json.dumps({"version": 1, "files": files}, separators=(",", ":")).encode()
        if len(manifest) > MAX_MANIFEST:
            raise ValueError("Staged photo manifest is too large")
        with _atomic_file(root, MANIFEST) as output:
            output.write(manifest)
        return len(expected)


def restore_photos(staging, target, *, uid=None, gid=None):
    """Copy verified staged photos to an offline root. Matching prior copies are safe to retry."""
    _separate(staging, target)
    with _private_staging(staging) as root, _directory(target) as destination:
        expected = _load_manifest(root)
        with _child_directory(root, (PAYLOAD,)) as payload:
            _verify(payload, expected)
            _discard_interrupted_files(destination)
            missing = []
            for parts, digest in expected.items():
                try:
                    with _child_directory(destination, parts[:-1]) as target_parent:
                        seen = _digest(target_parent, parts[-1])
                except FileNotFoundError:
                    missing.append(parts)
                else:
                    if seen != digest:
                        raise ValueError("Existing destination photo differs from staged copy")
            for parts in missing:
                with (
                    _child_directory(payload, parts[:-1]) as source_parent,
                    _child_directory(destination, parts[:-1], create=True, uid=uid, gid=gid) as target_parent,
                    _atomic_file(target_parent, parts[-1], uid=uid, gid=gid) as output,
                ):
                    if _digest(source_parent, parts[-1], output) != expected[parts]:
                        raise ValueError("Staged photo changed during restoration")
        return len(expected)


def verify_restored_photos(staging, target):
    """Verify the restored files against their count, paths, lengths and hashes."""
    _separate(staging, target)
    with _private_staging(staging) as root, _directory(target) as destination:
        expected = _load_manifest(root)
        _verify(destination, expected)
        return len(expected)
