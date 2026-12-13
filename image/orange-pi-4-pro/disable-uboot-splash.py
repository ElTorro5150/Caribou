"""Suppress the logo lookup in the pinned Orange Pi 4 Pro U-Boot package."""
import hashlib
import struct
import sys
from pathlib import Path

PACKAGE_OFFSET = 0x1004000
PACKAGE_LENGTH = 0x154000
PACKAGE_HASH = "227893cbd038d71c1d30d83606c812a47207999aad188d2bda76cf3cbcfb7b92"
FDT_OFFSET = 0x111D7B8 - PACKAGE_OFFSET
STAMP = 0x5F0A6C39
OLD_LOGO = b"bootlogo.bmp\0"
NEW_LOGO = b"nosplash.zzz\0"


def checksum(package):
    authenticated = bytearray(package)
    struct.pack_into("<I", authenticated, 20, STAMP)
    return sum(word for (word,) in struct.iter_unpack("<I", authenticated)) & 0xFFFFFFFF


def logo_properties(package):
    magic, total, tree, strings, _, _, _, _, strings_size, tree_size = struct.unpack_from(
        ">10I", package, FDT_OFFSET
    )
    assert magic == 0xD00DFEED and FDT_OFFSET + total <= 0x800 + 0x124000
    cursor = FDT_OFFSET + tree
    end = cursor + tree_size
    names = FDT_OFFSET + strings
    name_end = names + strings_size
    assert end <= FDT_OFFSET + total and name_end <= FDT_OFFSET + total
    positions = []
    while cursor < end:
        (token,) = struct.unpack_from(">I", package, cursor)
        cursor += 4
        if token == 1:
            cursor = (package.index(0, cursor, end) + 4) & ~3
        elif token == 3:
            size, offset = struct.unpack_from(">II", package, cursor)
            cursor += 8
            assert names + offset < name_end and cursor + size <= end
            name = package[names + offset:package.index(0, names + offset, name_end)]
            if name == b"logo,uboot":
                assert size == len(OLD_LOGO)
                positions.append(cursor)
            cursor = (cursor + size + 3) & ~3
        elif token == 9:
            break
        elif token not in (2, 4):
            raise ValueError(f"Unexpected FDT token {token}")
    assert len(positions) == 16
    return positions


def main(image):
    if not image.is_file() or image.stat().st_size != 5398069248:
        raise ValueError("Expected an Orange Pi Owner1-sized image")
    with image.open("r+b") as file:
        file.seek(PACKAGE_OFFSET)
        original = file.read(PACKAGE_LENGTH)
        if hashlib.sha256(original).hexdigest() != PACKAGE_HASH:
            raise ValueError("Unrecognized U-Boot package")
        assert original[:16].rstrip(b"\0") == b"sunxi-package"
        assert struct.unpack_from("<I", original, 20)[0] == checksum(original)
        package = bytearray(original)
        positions = logo_properties(package)
        for offset in positions:
            assert package[offset:offset + len(OLD_LOGO)] == OLD_LOGO
            package[offset:offset + len(NEW_LOGO)] = NEW_LOGO
        struct.pack_into("<I", package, 20, checksum(package))
        assert logo_properties(package) == positions
        allowed = set(range(20, 24)) | {i for pos in positions for i in range(pos, pos + len(NEW_LOGO))}
        assert all(a == b or i in allowed for i, (a, b) in enumerate(zip(original, package)))
        file.seek(PACKAGE_OFFSET)
        file.write(package)
        file.flush()
        file.seek(PACKAGE_OFFSET)
        assert file.read(PACKAGE_LENGTH) == package
    print("Changed 16 U-Boot logo references and verified the package checksum")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
