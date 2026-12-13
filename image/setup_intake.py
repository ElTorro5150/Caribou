"""Bounded descriptor-only reader for an already mounted read-only setup USB.

No mounting, device discovery, code execution, network or service activation.
The consumer must supply its own fixed trusted mount point after mounting with
ro,nodev,nosuid,noexec. A filled setup file must never enter the release image.
"""
import os
import stat
from bootstrap_config import MAX_INPUT_BYTES, parse


def read_setup(directory):
    result = read_fixed(directory,'steve-setup.json',MAX_INPUT_BYTES)
    parse(result)
    return result


def read_recovery(directory, selected):
    # Never discover/import a bundle unless the private setup explicitly selects
    # its exact digest and expected public identities.
    if selected is None:return None
    from identity_recovery import MAX_BUNDLE, selection
    selection(selected)
    return read_fixed(directory,'steve-identity-v1.json',MAX_BUNDLE)


def read_fixed(directory, name, limit):
    if (name,limit) not in (('steve-setup.json',MAX_INPUT_BYTES),('steve-identity-v1.json',131072)):
        raise ValueError('fixed-setup-file-required')
    root = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not os.fstatvfs(root).f_flag & os.ST_RDONLY:
            raise ValueError('setup-media-must-be-read-only')
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root)
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or not 1 <= before.st_size <= limit:
                raise ValueError('invalid-setup-file-metadata')
            raw = bytearray()
            while len(raw) <= limit:
                chunk = os.read(fd, min(4096, limit+1-len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
            after = os.fstat(fd)
            if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns) != (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns):
                raise ValueError('setup-file-changed-during-read')
            result = bytes(raw)
            if not 1 <= len(result) <= limit:raise ValueError('invalid-setup-file-size')
            return result
        finally:
            os.close(fd)
    finally:
        os.close(root)
