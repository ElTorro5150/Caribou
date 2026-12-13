"""Pure pixel-only branding for the reviewed public SonicPad FAT resource.

Does not open devices, execute boot code, alter metadata or use a live capture.
The public container omits trailing zero partition slack. Pad only in memory and
require all changed extents inside its existing payload before preserving length.
"""
import struct
SIZE=4194304

def replacement(original, bgra):
    payload_length = len(original)
    if not 2457738 <= payload_length <= SIZE:
        raise ValueError("public-payload-length")
    original = original.ljust(SIZE, b"\x00")
    if len(original) != SIZE or len(bgra) != 2457600:
        raise ValueError('size_guard')
    u16 = lambda off: struct.unpack_from('<H', original, off)[0]
    if original[510:512] != b'U\xaa' or (u16(11), original[13], u16(14), original[16], u16(17), u16(19), u16(22)) != (512, 2, 1, 2, 256, 16384, 32):
        raise ValueError('vendor_layout_guard')
    root = (1 + 2 * 32) * 512
    start = root + 256 * 32
    entries = []
    for off in range(root, root + 256 * 32, 32):
        entry = original[off:off + 32]
        if entry[0] == 0:
            break
        if entry[0] == 229 or entry[11] == 15 or entry[11] & 24:
            continue
        if entry[:11] == b'BOOTLOGOBMP':
            entries.append(entry)
    if len(entries) != 1:
        raise ValueError('bitmap_identity_guard')
    entry = entries[0]
    length = struct.unpack_from('<I', entry, 28)[0]
    if length != 2457738:
        raise ValueError('bitmap_size_guard')
    cluster = struct.unpack_from('<H', entry, 26)[0]
    seen = set()
    pieces = []
    offsets = []
    while cluster < 65528:
        if cluster < 2 or cluster in seen:
            raise ValueError('cluster_chain_guard')
        seen.add(cluster)
        off = start + (cluster - 2) * 1024
        if off < start or off + 1024 > len(original):
            raise ValueError('extent_guard')
        offsets.append(off)
        pieces.append(original[off:off + 1024])
        cluster = struct.unpack_from('<H', original, 512 + cluster * 2)[0]
    image = b''.join(pieces)[:length]
    if len(image) != length or image[:2] != b'BM' or struct.unpack_from('<IIIIiiHHII', image, 2) != (2457738, 0, 138, 124, 1024, 600, 1, 32, 3, 2457600) or (struct.unpack_from('<4I', image, 54) != (16711680, 65280, 255, 4278190080)):
        raise ValueError('bitmap_format_guard')
    pixels = b''.join((bgra[row * 4096:(row + 1) * 4096] for row in range(599, -1, -1)))
    candidate = bytearray(original)
    segments = []
    remaining = len(pixels)
    logical = 138
    cursor = 0
    while remaining:
        physical = offsets[logical // 1024] + logical % 1024
        count = min(1024 - logical % 1024, remaining)
        if segments and segments[-1][0] + segments[-1][1] == physical:
            segments[-1] = (segments[-1][0], segments[-1][1] + count)
        else:
            segments.append((physical, count))
        candidate[physical:physical + count] = pixels[cursor:cursor + count]
        logical += count
        cursor += count
        remaining -= count
    cursor = 0
    for off, count in sorted(segments):
        if candidate[cursor:off] != original[cursor:off]:
            raise ValueError('nonpixel_change')
        cursor = off + count
    if candidate[cursor:] != original[cursor:]:
        raise ValueError('nonpixel_change')
    if any(off + count > payload_length for off, count in segments):
        raise ValueError("pixels-outside-public-payload")
    return (bytes(candidate[:payload_length]), segments)
