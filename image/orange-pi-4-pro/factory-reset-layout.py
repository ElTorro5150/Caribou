"""Assemble a three-partition recovery candidate into a new regular image file.

The stable boot, factory-active root, and recovery root are prepared and
verified separately. This module never opens a physical disk.
"""
import argparse
import hashlib
import os
from pathlib import Path
import stat
import struct

SECTOR = 512
ALIGNMENT = 1024 * 1024
BOOT_OFFSET = 32 * ALIGNMENT
MAX_CARD = 126437294080
IMAGE_SIGNATURE = bytes.fromhex("55aa")
PART = struct.Struct("<B3sB3sII")
CHS = bytes.fromhex("feffff")


def regular(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
        raise ValueError(f"Expected a regular image file: {path.name}")
    return info.st_size


def sha256_region(stream, size):
    digest = hashlib.sha256()
    for block in chunks(stream, size):
        digest.update(block)
    return digest.hexdigest()


def chunks(stream, size):
    while size:
        data = stream.read(min(size, 4 * ALIGNMENT))
        if not data:
            raise OSError("Image ended before its stated size")
        size -= len(data)
        yield data


def ext4_uuid(path):
    with path.open("rb") as stream:
        stream.seek(1024)
        superblock = stream.read(120)
    if len(superblock) != 120 or superblock[56:58] != bytes.fromhex("53ef"):
        raise ValueError(f"Expected an ext4 filesystem: {path.name}")
    uuid = superblock[104:120]
    if not any(uuid):
        raise ValueError(f"Expected a nonzero filesystem UUID: {path.name}")
    return uuid


def plan(sizes):
    if len(sizes) != 3 or any(size <= 0 or size % SECTOR for size in sizes):
        raise ValueError("Each partition must have a positive sector-aligned size")
    parts = []
    end = BOOT_OFFSET
    for size in sizes:
        start = (end + ALIGNMENT - 1) // ALIGNMENT * ALIGNMENT
        parts.append((start, size))
        end = start + size
    if end > MAX_CARD:
        raise ValueError("The image does not fit the designated 128 GB card")
    return parts


def mbr(base, parts, boot_uuid):
    if len(base) != SECTOR or base[510:] != IMAGE_SIGNATURE:
        raise ValueError("Expected a bootable MBR from the reviewed base")
    status, _, kind, _, start, _ = PART.unpack_from(base, 446)
    if status not in (0, 128) or kind != 0x83 or start * SECTOR != BOOT_OFFSET or any(base[462:510]):
        raise ValueError("Unexpected source partition table")
    if len(boot_uuid) != 16 or not any(boot_uuid):
        raise ValueError("Expected a nonzero boot filesystem UUID")
    # Each build formats a fresh boot filesystem. Derive its MBR disk signature
    # here so different builds do not inherit the same PARTUUIDs from the base.
    digest = hashlib.sha256(b"Caribou SD MBR v1\x00" + boot_uuid).digest()
    disk_id = int.from_bytes(digest[:4], "little")
    base_id = int.from_bytes(base[440:444], "little")
    while disk_id in (0, 0xffffffff, base_id):
        disk_id = (disk_id + 1) & 0xffffffff
    result = bytearray(base)
    struct.pack_into("<I", result, 440, disk_id)
    for index, (offset, size) in enumerate(parts):
        PART.pack_into(result, 446 + index * PART.size, status if index == 0 else 0,
                       CHS, 0x83, CHS, offset // SECTOR, size // SECTOR)
    return bytes(result)


def assemble(base, expected_base, partitions, output):
    size = regular(base)
    if size <= BOOT_OFFSET:
        raise ValueError("Missing source boot area")
    sizes = [regular(path) for path in partitions]
    parts = plan(sizes)
    uuids = [ext4_uuid(path) for path in partitions]
    if len(set(uuids)) != 3:
        raise ValueError("The partition filesystems must have distinct UUIDs")
    with base.open("rb") as source:
        prefix = source.read(BOOT_OFFSET)
        if len(prefix) != BOOT_OFFSET:
            raise OSError("Source image ended within the boot area")
        digest = hashlib.sha256(prefix)
        for block in chunks(source, size - BOOT_OFFSET):
            digest.update(block)
        if source.read(1) or digest.hexdigest() != expected_base:
            raise ValueError("Source image failed SHA-256 verification")
    first_sector = mbr(prefix[:SECTOR], parts, uuids[0])
    expected_prefix = hashlib.sha256(first_sector + prefix[SECTOR:]).hexdigest()
    fingerprints = []
    created = False
    try:
        with output.open("x+b") as result:
            created = True
            result.write(first_sector)
            result.write(prefix[SECTOR:])
            zero = bytes(4 * ALIGNMENT)
            for path, (offset, length) in zip(partitions, parts):
                digest = hashlib.sha256()
                result.seek(offset)
                with path.open("rb") as data:
                    for block in chunks(data, length):
                        digest.update(block)
                        if block == zero[:len(block)]:
                            result.seek(len(block), os.SEEK_CUR)
                        else:
                            result.write(block)
                    if data.read(1):
                        raise ValueError("Partition source grew during assembly")
                fingerprints.append(digest.hexdigest())
            result.truncate(parts[-1][0] + parts[-1][1])
            result.flush()
            os.fsync(result.fileno())
            result.seek(0)
            if sha256_region(result, BOOT_OFFSET) != expected_prefix:
                raise OSError("Boot area readback did not match")
            for expected, (offset, length) in zip(fingerprints, parts):
                result.seek(offset)
                if sha256_region(result, length) != expected:
                    raise OSError("Partition readback did not match")
    except BaseException:
        if created:
            output.unlink(missing_ok=True)
        raise
    return parts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("base_sha256")
    parser.add_argument("boot", type=Path)
    parser.add_argument("active", type=Path)
    parser.add_argument("recovery", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if len(args.base_sha256) != 64 or any(char not in "0123456789abcdef" for char in args.base_sha256):
        parser.error("base_sha256 must be a lowercase SHA-256")
    parts = assemble(args.base, args.base_sha256, [args.boot, args.active, args.recovery], args.output)
    for label, (offset, length) in zip(("boot", "active", "recovery"), parts):
        print(f"{label}: offset={offset} bytes={length}")


if __name__ == "__main__":
    main()
