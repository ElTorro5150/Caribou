"""Lossless Android sparse encoding using RAW and explicit zero FILL only.

No DONT_CARE chunks: every output block has a defined value.
Matches the vendor sparse_format.h v1 format; offline streams only.
"""
import hashlib
import struct
import zlib

BLOCK = 4096
MAGIC = 0xed26ff3a
RAW, FILL = 0xcac1, 0xcac2


def encode(source, size, destination):
    if size <= 0 or size % BLOCK or size // BLOCK > 0xffffffff:
        raise ValueError('Invalid aligned source size')
    destination.seek(0)
    destination.truncate()
    destination.write(bytes(28))
    remaining, chunks, crc = size, 0, 0
    digest = hashlib.sha256()
    while remaining:
        data = source.read(min(1024 * 1024, remaining))
        if not data or len(data) % BLOCK:
            raise ValueError('Truncated or unaligned source')
        remaining -= len(data)
        crc = zlib.crc32(data, crc)
        digest.update(data)
        start = 0
        while start < len(data):
            zero = data[start:start + BLOCK] == bytes(BLOCK)
            end = start + BLOCK
            while end < len(data) and (data[end:end + BLOCK] == bytes(BLOCK)) == zero:
                end += BLOCK
            count = (end - start) // BLOCK
            payload = bytes(4) if zero else data[start:end]
            destination.write(struct.pack('<HHII', FILL if zero else RAW, 0, count, 12 + len(payload)))
            destination.write(payload)
            chunks += 1
            start = end
    length = destination.tell()
    destination.seek(0)
    destination.write(struct.pack('<IHHHHIIII', MAGIC, 1, 0, 28, 12, BLOCK, size // BLOCK, chunks, crc))
    destination.flush()
    return dict(encodedBytes=length, expandedBytes=size, sha256=digest.hexdigest())


def verify(source, encoded_size, expected_size, expected_sha256):
    def read(size):
        data = source.read(size)
        if len(data) != size:
            raise ValueError('Truncated sparse image')
        return data
    source.seek(0)
    magic, major, minor, fh, ch, block, blocks, chunks, expected_crc = struct.unpack('<IHHHHIIII', read(28))
    if (magic, major, minor, fh, ch, block) != (MAGIC, 1, 0, 28, 12, BLOCK):
        raise ValueError('Unsupported sparse header')
    if blocks * block != expected_size or chunks > blocks:
        raise ValueError('Invalid sparse geometry')
    total, crc, digest = 0, 0, hashlib.sha256()
    for _ in range(chunks):
        kind, reserved, count, length = struct.unpack('<HHII', read(12))
        if reserved or not count or total + count > blocks:
            raise ValueError('Invalid sparse chunk')
        if kind == RAW and length == 12 + count * block:
            remaining = count * block
            while remaining:
                data = read(min(1024 * 1024, remaining))
                crc = zlib.crc32(data, crc)
                digest.update(data)
                remaining -= len(data)
        elif kind == FILL and length == 16:
            pattern = read(4)
            if pattern != bytes(4):
                raise ValueError('Unexpected nonzero fill')
            remaining = count * block
            while remaining:
                data = bytes(min(1024 * 1024, remaining))
                crc = zlib.crc32(data, crc)
                digest.update(data)
                remaining -= len(data)
        else:
            raise ValueError('Unsupported or malformed chunk')
        total += count
    if total != blocks or source.tell() != encoded_size or crc != expected_crc or digest.hexdigest() != expected_sha256:
        raise ValueError('Sparse image verification failed')
    return True
