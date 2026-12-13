"""Read-only, bounded IMAGEWTY v3 directory inspection.

Layout reference: https://github.com/Ithamar/awutils/blob/master/imagewty.h
No extraction, execution, repacking, or device access is performed.
"""
from dataclasses import dataclass
import array
import struct
import sys


@dataclass(frozen=True)
class Entry:
    index: int
    name: str
    main_type: bytes
    sub_type: bytes
    offset: int
    size: int
    stored_size: int


def inventory(stream, image_size):
    stream.seek(0)
    header = stream.read(1024)
    if len(header) != 1024 or header[:8] != b'IMAGEWTY':
        raise ValueError('Invalid image header')
    if struct.unpack_from('<I', header, 8)[0] != 0x300:
        raise ValueError('Unsupported header version')
    declared = struct.unpack_from('<I', header, 24)[0]
    if declared != image_size:
        raise ValueError('Image size mismatch')
    count = struct.unpack_from('<I', header, 60)[0]
    if not 0 < count <= 4096:
        raise ValueError('Invalid directory count')
    directory_end = 1024 * (count + 1)
    if directory_end > image_size:
        raise ValueError('Truncated directory')
    result = []
    for index in range(count):
        stream.seek(1024 * (index + 1))
        item = stream.read(1024)
        if len(item) != 1024:
            raise ValueError('Truncated entry')
        if struct.unpack_from('<I', item, 4)[0] != 1024:
            raise ValueError('Unsupported entry header')
        raw_name = item[36:292].split(b'\0', 1)[0]
        name = raw_name.decode('ascii')
        if not name or '/' in name or '\\' in name or name in ('.', '..'):
            raise ValueError('Unsafe entry name')
        stored, size, offset = struct.unpack_from('<QQQ', item, 292)
        if size > stored or offset < directory_end or offset + stored > image_size:
            raise ValueError('Payload outside image')
        result.append(Entry(index, name, item[8:16], item[16:32], offset, size, stored))
    ranges = sorted((e.offset, e.offset + e.stored_size) for e in result if e.stored_size)
    if any(left[1] > right[0] for left, right in zip(ranges, ranges[1:])):
        raise ValueError('Overlapping payloads')
    return result


def payload_word_sum(stream, entry):
    """Bounded-memory LE word checksum; never reads beyond this entry."""
    stream.seek(entry.offset)
    remaining = entry.stored_size
    total = 0
    while remaining:
        count = min(1024 * 1024, remaining)
        data = stream.read(count)
        if len(data) != count:
            raise ValueError('Truncated payload')
        remaining -= count
        data += b'\0' * (-len(data) % 4)
        words = array.array('I')
        if words.itemsize != 4:
            raise ValueError('Unsupported native word size')
        words.frombytes(data)
        if sys.byteorder != 'little':
            words.byteswap()
        total = (total + sum(words)) & 0xffffffff
    return total
