"""Offline, read-only verification of the Orange Pi Caribou Beta 2.0.0-Beta2 SD image.

Python 3.11+ on a 64-bit host. No mount, temporary files or image executables.
Checks allocated paths and known application state, not erased blocks.
"""
import argparse
import hashlib
import json
import mmap
import re
import stat
import struct
import sys
from functools import lru_cache
from pathlib import Path

MIB = 1 << 20
ICON_SHA256 = "b661dcba0d9a89a9d2d0a2dc2c9ba4b15bb065d08e584f3e72cdaa8670eae60a"
WEB = "srv/frameos/steve5150/app/steve5150/"
PRISTINE = "usr/lib/steve-factory/pristine-root.img"


class VerificationError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def u16(buf, pos):
    return struct.unpack_from("<H", buf, pos)[0]


def u32(buf, pos):
    return struct.unpack_from("<I", buf, pos)[0]


class Ext4:
    """Minimal reader for clean ext4 partitions with standard extents on this board."""
    def __init__(self, raw, start, size, label):
        self.raw, self.start, self.size = raw, start, size
        sb = self.read(1024, 1024)
        require(u16(sb, 56) == 0xef53 and u16(sb, 58) == 1 and not (u32(sb, 96) & 4),
                "Expected a clean ext4 partition")
        require(sb[120:136].rstrip(b"\0") == label, "Unexpected partition label")
        self.blocksize = 1024 << u32(sb, 24)
        self.inode_count = u32(sb, 0)
        self.per_group = u32(sb, 40)
        self.inode_size = u16(sb, 88)
        self.desc_size = u16(sb, 254) if u32(sb, 96) & 128 else 32
        require(self.blocksize == 4096 and self.inode_size == 256
                and self.desc_size in (32, 64) and self.per_group > 0,
                "Unsupported ext4 geometry")

    def read(self, offset, length):
        require(0 <= offset <= offset + length <= self.size, "Out-of-bounds ext4 read")
        return self.raw[self.start + offset:self.start + offset + length]

    @lru_cache(maxsize=2048)
    def inode(self, number):
        require(1 <= number <= self.inode_count, "Invalid inode number")
        group, index = divmod(number - 1, self.per_group)
        desc = self.read(self.blocksize + group * self.desc_size, self.desc_size)
        table = u32(desc, 8) + ((u32(desc, 40) << 32) if self.desc_size == 64 else 0)
        return self.read(table * self.blocksize + index * self.inode_size, self.inode_size)

    def extents(self, node, depth=None):
        require(u16(node, 0) == 0xf30a and u16(node, 6) <= 5
                and (depth is None or u16(node, 6) == depth), "Invalid extent tree")
        depth = u16(node, 6)
        count = u16(node, 2)
        require((count + 1) * 12 <= len(node), "Invalid extent count")
        for i in range(12, 12 * (count + 1), 12):
            if depth:
                child = u32(node, i + 4) + (u16(node, i + 8) << 32)
                yield from self.extents(self.read(child * self.blocksize, self.blocksize), depth - 1)
            else:
                length = u16(node, i + 4)
                block = u32(node, i + 8) + (u16(node, i + 6) << 32)
                require(length > 0, "Invalid extent length")
                # Unwritten extents read as holes.
                if length <= 32768:
                    yield u32(node, i) * self.blocksize, block * self.blocksize, length * self.blocksize

    def length(self, number):
        inode = self.inode(number)
        return u32(inode, 4) + (u32(inode, 108) << 32)

    def chunks(self, number):
        inode = self.inode(number)
        size = self.length(number)
        if not size:
            return
        require(u32(inode, 32) & 0x80000, "Expected extent-mapped file")
        end = 0
        for logical, physical, count in self.extents(inode[40:100]):
            if logical >= size:
                break
            require(logical >= end, "Overlapping extents")
            while end < logical:
                length = min(4 * MIB, logical - end)
                yield bytes(length)
                end += length
            count = min(count, size - logical)
            while count:
                length = min(4 * MIB, count)
                yield self.read(physical, length)
                end += length
                physical += length
                count -= length
        while end < size:
            length = min(4 * MIB, size - end)
            yield bytes(length)
            end += length

    def entries(self, number):
        require(stat.S_ISDIR(u16(self.inode(number), 0)), "Expected a directory")
        require(self.length(number) <= 64 * MIB, "Directory unexpectedly large")
        data = b"".join(self.chunks(number))
        for start in range(0, len(data), self.blocksize):
            pos = start
            while pos < start + self.blocksize:
                child, length, n = struct.unpack_from("<IHB", data, pos)
                require(8 + n <= length <= start + self.blocksize - pos and length % 4 == 0,
                        "Invalid directory record")
                if child:
                    name = data[pos + 8:pos + 8 + n].decode("utf-8", "surrogateescape")
                    require(name and "/" not in name and "\0" not in name, "Invalid name")
                    if name not in (".", ".."):
                        yield name, child
                pos += length

    def inventory(self):
        todo = [("", 2)]
        seen = set()
        paths = {}
        while todo:
            parent, number = todo.pop()
            require(number not in seen, "Duplicate directory inode")
            seen.add(number)
            for name, child in self.entries(number):
                path = parent + name
                require(path not in paths, "Duplicate filesystem entry")
                paths[path] = child
                if stat.S_ISDIR(u16(self.inode(child), 0)):
                    todo.append((path + "/", child))
        self.paths = paths

    def file(self, path):
        number = self.paths.get(path)
        require(number and stat.S_ISREG(u16(self.inode(number), 0)),
                "Missing or invalid required regular file")
        return number

    def content(self, path):
        number = self.file(path)
        require(self.length(number) <= 16 * MIB, "Oversized application file")
        return b"".join(self.chunks(number))


def partitions(raw):
    expected = ((32, 192, b"STEVE_BOOT"), (224, 5116, b"STEVE_SYSTEM"),
                (5340, 10240, b"STEVE_RECOVERY"))
    require(len(raw) == 15580 * MIB and raw[510:512] == b"\x55\xaa"
            and not any(raw[494:510]), "Unexpected SD image layout")
    result = []
    for i, (start, size, label) in enumerate(expected):
        entry = raw[446 + i * 16:462 + i * 16]
        require(entry[4] == 0x83 and (u32(entry, 8), u32(entry, 12)) == (start * 2048, size * 2048),
                "Unexpected partition bounds")
        result.append(Ext4(raw, start * MIB, size * MIB, label))
    return result


# Hashes of the two bundled placeholders and default settings in the shared
# factory image. Refuse even an ordinary owner photo renamed to "01.png".
FACTORY_DEFAULTS = {
    "var/lib/steveos-frameos-smoke/assets/01.png": "ac87a53623932e92b4652f0c140538c703bb85b25bf7104237521cd41b7103fd",
    "var/lib/steveos-frameos-smoke/assets/02.png": "674f54763c67a6025800b6559ae1310e600d79cda24150fb67e2ca8dbca9e608",
    "var/lib/steveos-ssmp/display_schedule.json": "f33c6c88d5f50c745f2c9c5ab000b3967d2732496539028884790937aae24254",
    "var/lib/steveos-weather/weather_settings.json": "4b7914203ad67b3ddd7f9f9c0671d4fa4a2834a75e856dcadd570944f74285e1",
}
EMPTY_PREFIXES = (
    "etc/NetworkManager/system-connections/", "etc/ssl/private/",
    "var/lib/NetworkManager/", "var/lib/tailscale/", "var/lib/steveos-caddy/",
    "var/lib/steveos/ssh-identity-restore/", "var/lib/steveos-ssmp/backups/",
    "var/lib/steveos-ssmp/staging/", "var/log/journal/", "var/log/caddy/",
    "var/log/private/", "var/backups/", "usr/local/share/caribou/cowbell/",
    "root/.ssh/", "root/.step/", "opt/steveos/frameos-smoke/state/",
)
DEFAULT_HOME = {
    "home/steve", "home/steve/.bash_logout", "home/steve/.profile", "home/steve/.bashrc",
    "root/.profile", "root/.bashrc", "root/.ssh", "root/.step", "var/lib/caddy/.bashrc",
    "var/lib/caddy/.bash_logout", "var/lib/caddy/.profile",
}
DENY_NAMES = {
    "authorized_keys", "authorized_keys2", "known_hosts", "id_rsa", "id_ed25519", "id_ecdsa",
    "identity.tar", "calendar.json", "voice-key.json", "owner-ready", "tailscaled.state",
    "steve-maintenance-run", "device.json", "draft.json", "root.crt", "intermediate.crt",
    ".bash_history", ".zsh_history", ".netrc", ".git-credentials",
}


def check_privacy(fs, is_system):
    for path, number in fs.paths.items():
        require(not path.startswith(("var/lib/caribou-matter","home/steve/caribou-matter-lab","run/caribou-matter","var/backups/caribou")), "Matter or backup owner state in image")
        require(not path.startswith("srv/frameos/steve5150/app/arm64-runtime/bin/"), "Unexpected host launcher")
        name = path.rsplit("/", 1)[-1].lower()
        require(name not in DENY_NAMES and not name.startswith(("ssh_host_", "ssmp.sqlite", "tailscaled.state"))
                and not name.endswith((".key", ".p7m", ".pfx", ".p12", ".nmconnection"))
                and "maintenance" not in name, "Unexpected identity, network, backup or maintenance artifact")
        require(not path.startswith(EMPTY_PREFIXES), "Unexpected entry in empty factory directory")
        if path.startswith(("home/", "root/", "var/lib/caddy/")):
            require(is_system and (path in DEFAULT_HOME or re.fullmatch(
                r"home/steve/\.bashrc\.pre-caribou-terminal-\d{8}T\d+Z", path)),
                "Unexpected user-specific file")
        if path.startswith("etc/sudoers.d/"):
            require(name in {"90-steveos-reboot", "90-steveos-poweroff", "readme"}, "Unexpected sudo policy")
        if path.startswith(("var/lib/steve", "var/lib/caribou")):
            if not stat.S_ISDIR(u16(fs.inode(number), 0)):
                require(is_system and (path in FACTORY_DEFAULTS or path == "var/lib/steveos-first-run/pending"),
                        "Unexpected writable application state")
    if "etc/machine-id" in fs.paths:
        require(not fs.content("etc/machine-id"), "Machine identity already populated")
    if is_system:
        require(not fs.content("var/lib/steveos-first-run/pending"), "Incorrect provisioning marker")
        for path, digest in FACTORY_DEFAULTS.items():
            require(hashlib.sha256(fs.content(path)).hexdigest() == digest, "Unexpected photo or default setting")
        config = json.loads(fs.content("opt/steveos/frameos-smoke/frame.json"))
        require(not config.get("frameAccessKey"), "FrameOS was pre-provisioned")


def check_web(fs):
    require(fs.content("etc/steveos/build-version").strip() == b"Caribou Beta v2.0.0-Beta2",
            "Expected Caribou Beta v2.0.0-Beta2")
    icon = fs.content(WEB + "static/caribou-icon.png")
    require(hashlib.sha256(icon).hexdigest() == ICON_SHA256, "Caribou PNG hash mismatch")
    index = fs.content(WEB + "templates/index.html")
    connections = fs.content(WEB + "templates/integrations.html")
    for html in [index, connections]:
        for rel in (b'icon', b'apple-touch-icon'):
            require(re.search(rb'<link\b[^>]*rel="' + rel + rb'"[^>]*caribou-icon\.png', html),
                    "Missing CSMP browser or home-screen icon reference")
        require(not re.search(rb'>\s*5150\s*<|steve-icon', html), "Stale numeric or Steve badge")
    require(re.search(rb'<img\b[^>]*class="mark"[^>]*caribou-icon\.png', index)
            and b"caribou-icon-1" in index and b"steve.webmanifest" in index,
            "Missing CSMP header, stylesheet version, or manifest")
    manifest = json.loads(fs.content(WEB + "static/steve.webmanifest"))
    require(manifest.get("name") == manifest.get("short_name") == "Caribou"
            and manifest.get("icons") and all(item.get("src") == "caribou-icon.png"
                                               and item.get("type") == "image/png"
                                               for item in manifest["icons"]), "Incorrect web manifest")


def compare_recovery(main, recovery):
    image = recovery.file(PRISTINE)
    require(recovery.length(image) == main.size, "Pristine system size mismatch")
    offset = 0
    digest = hashlib.sha256()
    for data in recovery.chunks(image):
        require(data == main.read(offset, len(data)), "Pristine image differs from system partition")
        digest.update(data)
        offset += len(data)
    manifest = json.loads(recovery.content(PRISTINE[:-4] + ".json"))
    require(offset == manifest["size"] == main.size and manifest["sha256"] == digest.hexdigest(),
            "Pristine recovery manifest mismatch")


def verify(path):
    require(path.suffix.lower() == ".img" and path.is_file() and not path.is_symlink(),
            "Expected a regular .img file")
    with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as raw:
        boot, system, recovery = partitions(raw)
        for fs in (boot, system, recovery):
            fs.inventory()
            check_privacy(fs, fs is system)
        print("OFFLINE_FACTORY_STATE=PASS", flush=True)
        compare_recovery(system, recovery)
        print("OFFLINE_RECOVERY_MATCH=PASS", flush=True)
        check_web(system)
        require("etc/systemd/system/multi-user.target.wants/caribou-matter.service" in system.paths,"Startup link missing")
        power = system.content("usr/local/libexec/steveos-menu-power.py")
        settings = system.content("usr/local/libexec/steveos-first-run.py")
        require(b"allow-cowbell" in power, "Voice handler missing")
        require(b"matterActions" in settings, "Settings missing")
        require(b"settings-matter-key" in power and b"settings-matter-key" in settings,
                "Device naming controls missing")
        require(b"settings-matter-key" in system.content("opt/steveos/frameos-smoke/scenes.json"),
                "Device name keyboard missing")
        print("OFFLINE_MATTER=PASS")
        print("OFFLINE_CARIBOU_ICON=PASS", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    try:
        verify(parser.parse_args().image)
    except VerificationError as error:
        print(f"FAIL: {error}", file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print(f"FAIL: {type(error).__name__} during offline verification", file=sys.stderr)
        sys.exit(1)
