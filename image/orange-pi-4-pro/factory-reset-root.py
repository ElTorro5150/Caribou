"""Verify and replace an existing regular-file factory reset fixture on Linux."""

import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import stat


CHUNK_SIZE = 4 * 1024 * 1024


def _identity(info):
    return info.st_dev, info.st_ino


def _source_state(info):
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def _open_fixture(path, *, writable):
    # O_PATH pins the inode without opening a possible block device or FIFO for I/O.
    # Reopening the descriptor's procfs link avoids a second lookup of the user path.
    reference = os.open(path, os.O_PATH | os.O_NOFOLLOW)
    try:
        info = os.fstat(reference)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Each fixture must be a regular file with one link")
        flags = os.O_RDWR if writable else os.O_RDONLY
        descriptor = os.open(f"/proc/self/fd/{reference}", flags | os.O_NONBLOCK)
        with os.fdopen(descriptor, "r+b" if writable else "rb", buffering=0) as stream:
            yield stream
    finally:
        os.close(reference)


def _blocks(stream, size):
    remaining = size
    while remaining:
        block = stream.read(min(CHUNK_SIZE, remaining))
        if not block:
            raise OSError("Fixture ended before the requested size")
        remaining -= len(block)
        yield block


def _digest(stream, size, progress=None):
    stream.seek(0)
    checksum = hashlib.sha256()
    done = 0
    for block in _blocks(stream, size):
        checksum.update(block)
        if progress is not None:
            done += len(block)
            progress(done)
    return checksum.hexdigest()


def _rewrite(source, target, *, size, sha256):
    """Rewrite two already-locked fixture streams after verifying preconditions."""
    source_info = os.fstat(source.fileno())
    if source_info.st_size != size or os.fstat(target.fileno()).st_size != size:
        raise ValueError("Fixture sizes must match the pinned size")
    if _digest(source, size) != sha256:
        raise ValueError("Factory source SHA-256 does not match")
    if _source_state(os.fstat(source.fileno())) != _source_state(source_info):
        raise ValueError("Factory source changed during verification")
    if os.fstat(target.fileno()).st_size != size:
        raise ValueError("Fixture target size changed during verification")

    source.seek(0)
    target.seek(0)
    for block in _blocks(source, size):
        pending = memoryview(block)
        while pending:
            count = target.write(pending)
            if not count:
                raise OSError("Fixture target write made no progress")
            pending = pending[count:]
    target.flush()
    os.fsync(target.fileno())

    if _source_state(os.fstat(source.fileno())) != _source_state(source_info):
        raise OSError("Factory source changed during rewrite")
    if _digest(target, size) != sha256 or os.fstat(target.fileno()).st_size != size:
        raise OSError("Factory target did not pass readback verification")


def restore_root(source, target, *, size, sha256):
    """Restore an offline fixture. Rerun with the same inputs after interruption."""
    import fcntl

    if type(size) is not int or size <= 0:
        raise ValueError("A positive pinned fixture size is required")
    if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", sha256):
        raise ValueError("A pinned SHA-256 digest is required")

    with _open_fixture(source, writable=False) as original, _open_fixture(target, writable=True) as output:
        if _identity(os.fstat(original.fileno())) == _identity(os.fstat(output.fileno())):
            raise ValueError("Factory source and target must be separate fixtures")
        fcntl.flock(original, fcntl.LOCK_SH | fcntl.LOCK_NB)
        fcntl.flock(output, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _rewrite(original, output, size=size, sha256=sha256.lower())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--size", type=int, required=True)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    restore_root(args.source, args.target, size=args.size, sha256=args.sha256)
