"""Offline verification of an Orange Pi Caribou release image.

Python 3.11+ on a 64-bit host. Never mount, modify or execute the image.
The dependency scanner uses a private host workspace for metadata and evidence.
Checks allocated paths and known application state, not erased blocks.
"""
import argparse
import hashlib
import json
import mmap
import re
import runpy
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
    # The previous media shared a signature inherited from the prepared base.
    donor_id = 0x1cd406cd
    boot_uuid = result[0].read(1024 + 104, 16)
    require(any(boot_uuid), "Empty boot filesystem UUID")
    digest = hashlib.sha256(b"Caribou SD MBR v1\x00" + boot_uuid).digest()
    expected_id = u32(digest, 0)
    while expected_id in (0, 0xffffffff, donor_id):
        expected_id = (expected_id + 1) & 0xffffffff
    require(u32(raw, 440) == expected_id, "Wrong SD disk signature")
    return result


# Hashes of the two wordless test slides and default settings in the shared
# factory image. Refuse even an ordinary owner photo renamed to "01.png".
FACTORY_DEFAULTS = {
    "var/lib/steveos-frameos-smoke/assets/01.png": "b7598c975c66a39e015ad3be0ea439273cf6e44a268ce82b92abe0fabdab841d",
    "var/lib/steveos-frameos-smoke/assets/02.png": "78f87c398a64d482e16b25aa07455b4cafb8ca9b037e5790d970f6fc95175859",
    "var/lib/steveos-ssmp/display_schedule.json": "f33c6c88d5f50c745f2c9c5ab000b3967d2732496539028884790937aae24254",
    "var/lib/steveos-weather/weather_settings.json": "4b7914203ad67b3ddd7f9f9c0671d4fa4a2834a75e856dcadd570944f74285e1",
}
EMPTY_PREFIXES = (
    "etc/NetworkManager/system-connections/", "etc/ssl/private/",
    "var/lib/NetworkManager/", "var/lib/tailscale/", "var/lib/steveos-caddy/",
    "var/lib/steveos/ssh-identity-restore/", "var/lib/steveos-ssmp/backups/",
    "var/lib/steveos-ssmp/staging/", "var/log/journal/", "var/log/caddy/",
    "var/log/private/", "var/backups/", "var/lib/private/caribou-cowbell/",
    "root/.ssh/", "root/.step/", "opt/steveos/frameos-smoke/state/",
)
DEFAULT_HOME = {
    "home/admin", "home/admin/.bash_logout", "home/admin/.profile", "home/admin/.bashrc",
    "root/.profile", "root/.bashrc", "root/.ssh", "root/.step", "var/lib/caddy/.bashrc",
    "var/lib/caddy/.bash_logout", "var/lib/caddy/.profile",
}
DENY_NAMES = {
    "authorized_keys", "authorized_keys2", "known_hosts", "id_rsa", "id_ed25519", "id_ecdsa",
    "identity.tar", "calendar.json", "voice-key.json", "owner-ready", "tailscaled.state",
    "steve-maintenance-run", "device.json", "draft.json", "root.crt", "intermediate.crt",
    ".bash_history", ".zsh_history", ".netrc", ".git-credentials",
}


def check_photo_directory(fs):
    path = "var/lib/steveos-frameos-smoke/assets"
    require(path in fs.paths, "Missing photo directory")
    node = fs.inode(fs.paths[path])
    require(u16(node, 0) == (stat.S_IFDIR | 0o700), "Restore requires a private 0700 photo directory")
    owner = [row.split(b":")[2:4] for row in fs.content("etc/passwd").splitlines()
             if row.startswith(b"admin:")]
    # Linux ext4 stores the high UID and GID halves in the OS-specific tail.
    uid = u16(node, 2) | u16(node, 120) << 16
    gid = u16(node, 24) | u16(node, 122) << 16
    require(uid != 0 and owner == [[str(uid).encode(), str(gid).encode()]],
            "Photo directory owner must match admin")


def check_privacy(fs, is_system):
    for path, number in fs.paths.items():
        require(not path.startswith(("var/lib/caribou-matter","home/admin/caribou-matter-lab","run/caribou-matter","var/backups/caribou")), "Matter or backup owner state in image")
        require(not path.startswith("srv/frameos/steve5150/app/arm64-runtime/bin/"), "Unexpected host launcher")
        name = path.rsplit("/", 1)[-1].lower()
        require(name not in DENY_NAMES and not name.startswith(("ssh_host_", "ssmp.sqlite", "tailscaled.state"))
                and not name.endswith((".key", ".p7m", ".pfx", ".p12", ".nmconnection"))
                and "maintenance" not in name, "Unexpected identity, network, backup or maintenance artifact")
        require(not path.startswith(EMPTY_PREFIXES), "Unexpected entry in empty factory directory")
        if path.startswith(("home/", "root/", "var/lib/caddy/")):
            require(is_system and (path in DEFAULT_HOME or re.fullmatch(
                r"home/admin/\.bashrc\.pre-caribou-terminal-\d{8}T\d+Z", path)),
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
        check_photo_directory(fs)
        checks = runpy.run_path(str(Path(__file__).with_name("verify-admin-decoder.py")))
        checks["account_policy"](fs.content)
        print("OFFLINE_ADMIN_POLICY=PASS", flush=True)
        for script in ("steveos-owner-touch.py", "steveos-owner-setup"):
            require(b"Create a password for the administrator account." in fs.content("usr/local/libexec/" + script),
                    "Unexpected administrator prompt in " + script)
        require(not fs.content("var/lib/steveos-first-run/pending"), "Incorrect provisioning marker")
        for path, digest in FACTORY_DEFAULTS.items():
            require(hashlib.sha256(fs.content(path)).hexdigest() == digest, "Unexpected photo or default setting")
        config = json.loads(fs.content("opt/steveos/frameos-smoke/frame.json"))
        require(not config.get("frameAccessKey"), "FrameOS was pre-provisioned")


def check_guest_sign_in(system, recovery):
    portal = runpy.run_path(str(Path(__file__).with_name("stage-firefox.py")))
    def readlink(path):
        entry = system.inode(system.paths[path])
        length = u32(entry, 4)
        require(stat.S_ISLNK(u16(entry, 0)) and 0 < length <= 60, "Unexpected portal symlink")
        return entry[40:40 + length].decode("ascii")
    portal["check"](system.content, lambda name: name in system.paths, readlink)
    for rel in portal["FILES"].values():
        entry = system.inode(system.paths[rel])
        require(stat.S_ISREG(u16(entry, 0)) and stat.S_IMODE(u16(entry, 0)) == 0o644
                and u16(entry, 2) == 0 and u16(entry, 120) == 0, "Unsafe portal file " + rel)
    config = json.loads(system.content("opt/steveos/frameos-smoke/frame.json"))
    require(config.get("bindHost") == config.get("frameHost") == "127.0.0.1"
            and config.get("frameAccess") == "private" and config.get("framePort") == 8787,
            "Unexpected native management exposure")
    require(b"8787" not in system.content("etc/steveos/ssmp.Caddyfile"),
            "Native management must stay outside the CSMP proxy")
    restore = system.content("usr/local/libexec/caribou-restore/caribou-restore-backup.py")
    reset = recovery.content("usr/lib/steve-factory/factory-reset-photos.py")
    require(b'source.read(4) == b"qoif"' in restore and b'block.startswith(b"qoif")' in reset,
            "Missing QOI restore guards")


def check_release(system, recovery):
    """The installed image and the rescue OS must describe the exact same selected build."""
    release = runpy.run_path(str(Path(__file__).with_name("release-version.py")))
    identity = release["current"]()
    for fs in (system, recovery):
        release["check_files"](fs.content)
        for name in release["FILES"]:
            node = fs.inode(fs.file(name))
            require(stat.S_IMODE(u16(node, 0)) == 0o644 and u16(node, 26) == 1
                    and u16(node, 2) == u16(node, 120) == u16(node, 24) == u16(node, 122) == 0,
                    "Unexpected metadata permissions or ownership for " + name)
    require(release["current"]() == identity, "Release changed during verification")
    return identity


def check_web(fs, identity):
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
            and b"steve.webmanifest" in index, "Missing CSMP header or manifest")
    for resource in ("steve5150.js", "steve5150.css"):
        tag = f"filename='{resource}', v='{identity['cache_key']}')".encode("ascii")
        require(index.count(tag) == 1 and index.count(f"filename='{resource}'".encode("ascii")) == 1,
                "Wrong release cache key for " + resource)
    manifest = json.loads(fs.content(WEB + "static/steve.webmanifest"))
    require(manifest.get("name") == manifest.get("short_name") == "Caribou"
            and manifest.get("icons") and all(item.get("src") == "caribou-icon.png"
                                               and item.get("type") == "image/png"
                                               for item in manifest["icons"]), "Incorrect web manifest")


def check_preferences(system):
    lib = "usr/local/libexec/"
    helper = system.content(lib + "steve-backup.py")
    restore = system.content(lib + "caribou-restore/caribou-restore-backup.py")
    require(b"frame_data_only=True" in restore and b"frame_data_only=False" in helper,
            "Owner restore must use the data-only verifier")
    tx = system.content(lib + "caribou-restore/restore_transaction.py")
    bundle = system.content(lib + "caribou-restore/bundle.py")
    for filename in (b"slideshow.json", b"wifi_strength.json", b"matter_labels.json"):
        require(all(filename in module for module in (helper, restore, bundle)),
                "Incomplete local preference backup support")
    require(b"merge_slideshow" in tx and b"frame_root=PHOTOS.parent" in restore,
            "Missing scene restore support")
    unit = system.content("etc/systemd/system/caribou-matter.service")
    require(b"CARIBOU_PREFERENCES_DIR=/var/lib/steveos-ssmp" in unit
            and b"Requires=caribou-restore-backup.service" in unit,
            "Smart Home preferences must wait for a successful restore")
    scripts = [p for p in system.paths if re.fullmatch("opt/caribou-matter/[a-f0-9]{20}/actions[.]js", p)]
    require(len(scripts) == 1 and b"matter_labels.json" in system.content(scripts[0]),
            "Missing portable Smart Home names")


def check_cowbell(system, boot, recovery, cowbell):
    # The separate rescue OS needs only the byte-identical pristine root checked
    # by compare_recovery. No standalone recordings belong on either other root.
    target = cowbell["TARGET"]
    prefix = target + "/"
    for fs in (boot, recovery):
        require(not any(name == target or name.startswith(prefix) for name in fs.paths),
                "Unexpected cowbell directory outside the factory system")
    _, pins = cowbell["manifest"]()
    require({name[len(prefix):] for name in system.paths if name.startswith(prefix)} == set(pins),
            "Expected exactly ten approved cowbell recordings")

    def check_node(path, mode):
        require(path in system.paths, "Missing cowbell path " + path)
        node = system.inode(system.paths[path])
        require(u16(node, 0) == mode and u16(node, 2) == u16(node, 120) == 0
                and u16(node, 24) == u16(node, 122) == 0
                and (stat.S_ISDIR(mode) or u16(node, 26) == 1), "Unsafe cowbell path " + path)

    for directory in Path(target).parents:
        if directory == Path("."):
            break
        name = directory.as_posix()
        require(name in system.paths, "Missing cowbell parent " + name)
        mode = u16(system.inode(system.paths[name]), 0)
        require(stat.S_ISDIR(mode) and mode & stat.S_IXOTH, "Inaccessible cowbell parent " + name)
    check_node(target, stat.S_IFDIR | 0o755)
    for name, digest in pins.items():
        check_node(prefix + name, stat.S_IFREG | 0o644)
        require(hashlib.sha256(system.content(prefix + name)).hexdigest() == digest,
                "Wrong factory cowbell recording " + name)


def check_puck(system, recovery, mimo):
    # Both reset choices use the pristine root. The rescue OS gets the helper
    # files from rsync but must never enable an interactive appliance service.
    require(not any(path in fs.paths for path in mimo["AUDIO_STATE"] for fs in (system, recovery)),
            "Unexpected speaker or microphone preferences")
    link = mimo["PUCK_LINK"]
    require(link in system.paths and link not in recovery.paths and mimo["PUCK_UNIT"] not in recovery.paths,
            "Puck service must start only on the normal root")
    inode = system.inode(system.paths[link])
    target = ("../" + mimo["PUCK"]).encode("ascii")
    require(stat.S_ISLNK(u16(inode, 0)) and u16(inode, 2) == u16(inode, 120) == 0
            and u32(inode, 4) == len(target) and inode[40:40+len(target)] == target,
            "Invalid puck service startup link")
    for path in mimo["PUCK_FILES"]:
        if path != mimo["PUCK_UNIT"]:
            require(recovery.content(path) == system.content(path), "Puck helper mismatch in recovery " + path)
            node = recovery.inode(recovery.paths[path])
            require(stat.S_IMODE(u16(node, 0)) == 0o644 and u16(node, 2) == u16(node, 120) == 0,
                    "Unsafe puck helper in recovery " + path)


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


def receipt_digest(receipt):
    """Check a completed controller log before independently verifying its raw image."""
    version = runpy.run_path(str(Path(__file__).with_name("release-version.py")))
    version["check_receipt"](receipt)

    def field(label):
        prefix = label.encode("ascii") + b"="
        values = [line[len(prefix):] for line in receipt.splitlines() if line.startswith(prefix)]
        require(len(values) == 1, "Missing or repeated " + label)
        return values[0]

    digest = field("FACTORY_IMAGE_SHA256")
    require(re.fullmatch(rb"[a-f0-9]{64}", digest), "Invalid image digest")
    for name in ("FACTORY_RESET_KEEP", "FACTORY_RESET_DELETE",
                 "FACTORY_OWNER_RESTORE", "FACTORY_OWNER_ENROLLMENT"):
        require(field(name) == b"PASS", "Missing successful test for " + name)
    require(field("FACTORY_BUILD_STATUS") == b"0", "Build failed")
    require(field("DEPENDENCY_GATE") == b"PASS image_sha256=" + digest,
            "Security result does not match the image")
    return digest.decode("ascii")


def verify(path, expected_sha256=None):
    require(path.suffix.lower() == ".img" and path.is_file() and not path.is_symlink(),
            "Expected a regular .img file")
    with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as raw:
        boot, system, recovery = partitions(raw)
        for fs in (boot, system, recovery):
            fs.inventory()
            check_privacy(fs, fs is system)
        print("OFFLINE_FACTORY_STATE=PASS", flush=True)
        identity = check_release(system, recovery)
        compare_recovery(system, recovery)
        runpy.run_path(str(Path(__file__).with_name("os-fixes") / "stage.py"))["check_rescue_sudo"](
            system.content, recovery.content)
        print("OFFLINE_RECOVERY_MATCH=PASS", flush=True)
        cloud = runpy.run_path(str(Path(__file__).with_name("retire-cloud-kernel.py")))
        cloud["check_image"](boot, system)
        # The recovery system has its own modules in addition to the pristine image.
        cloud["verify_paths"](recovery.paths)
        runpy.run_path(str(Path(__file__).with_name("stage-k13.py")))["check_image"](system, recovery)
        runpy.run_path(str(Path(__file__).with_name("stage-emmc-sd.py")))["check_image"](boot, system)
        check_web(system, identity)
        print(f"OFFLINE_RELEASE=PASS {identity['revision']} build={identity['build_number']}", flush=True)
        check_guest_sign_in(system, recovery)
        print("OFFLINE_FIREFOX_PORTAL=PASS", flush=True)
        check_preferences(system)
        updates = runpy.run_path(str(Path(__file__).with_name("updates") / "stage.py"))
        updates["check"](system.content)
        mimo = runpy.run_path(str(Path(__file__).with_name("mimo") / "stage.py"))
        mimo["check"](system.content)
        mimo["check_replacements"](recovery.content)
        for rel in mimo["REPLACEMENTS"]:
            path = mimo["MODULES"] + rel
            node = recovery.inode(recovery.paths[path])
            require(stat.S_ISREG(u16(node, 0)) and stat.S_IMODE(u16(node, 0)) == 0o644
                    and u16(node, 2) == 0 and u16(node, 120) == 0, "Unsafe recovery driver " + path)
        print("OFFLINE_HID_TUN=PASS")
        for fs in (boot, system):
            mimo["kernel_check"](lambda name: fs.chunks(fs.file(name)))
        for rel, info in mimo["FILES"].items():
            entry = system.inode(system.paths[rel])
            require(stat.S_ISREG(u16(entry, 0)) and stat.S_IMODE(u16(entry, 0)) == info["mode"]
                    and u16(entry, 2) == 0 and u16(entry, 120) == 0, "Unsafe display or audio file " + rel)
        cowbell = runpy.run_path(str(Path(__file__).with_name("cowbell") / "stage.py"))
        check_cowbell(system, boot, recovery, cowbell)
        print("OFFLINE_COWBELL_QUOTES=PASS")
        check_puck(system, recovery, mimo)
        print("OFFLINE_PUCK=PASS")
        print("OFFLINE_MIMO_AUDIO=PASS")
        board = Path(__file__).resolve().parent
        runpy.run_path(str(board / "os-fixes/stage.py"))["check"](
            system.content, lambda name: system.chunks(system.file(name)), lambda name: name in system.paths)
        runpy.run_path(str(board / "python-fixes/stage.py"))["check"](system.content, system.paths)
        runpy.run_path(str(board / "go-fixes/stage.py"))["check"](
            system.content, lambda name: system.chunks(system.file(name)))
        renderer = runpy.run_path(str(board / "renderer-fixes/stage.py"))
        renderer["check"](system.content, lambda name: system.chunks(system.file(name)),
                          lambda name: name in system.paths)
        footer = system.content(WEB + "templates/index.html")
        require(b"FrameOS admin remains" not in footer and b"Caribou uses FrameOS" in footer,
                "Obsolete renderer access instructions")
        guard_path = board / "library_profile.py"
        require(hashlib.sha256(guard_path.read_bytes()).hexdigest() == "a0c5416c268855ca2db354c42fd033fc1b281fb819b5eec9c5b30df30e04dd8f",
                "Changed LIBRARY_PROFILE checker")
        runpy.run_path(str(guard_path))["check_image"](system, recovery)
        print("OFFLINE_LIBRARY_PROFILE=PASS", flush=True)
        guard_path = board / "renderer-fixes/profile_guard.py"
        require(hashlib.sha256(guard_path.read_bytes()).hexdigest() == "06512d028d2ee290ed2989771ff567a0fd74196992a5ffe3c66a88b4b9f3ddd7",
                "Changed RENDERER_PROFILE checker")
        runpy.run_path(str(guard_path))["check_image"](system)
        print("OFFLINE_RENDERER_PROFILE=PASS", flush=True)
        print("OFFLINE_RENDERER=PASS", flush=True)
        print("OFFLINE_SECURITY_UPGRADES=PASS", flush=True)
        link = system.inode(system.paths[updates["LINK"]])
        target = ("../" + updates["TIMER"]).encode()
        require(stat.S_ISLNK(u16(link, 0)) and u32(link, 4) == len(target)
                and link[40:40+len(target)] == target, "Invalid security timer link")
        for rel in updates["FILES"].values():
            entry = system.inode(system.paths[rel])
            require(stat.S_ISREG(u16(entry, 0)) and stat.S_IMODE(u16(entry, 0)) == 0o644
                    and u16(entry, 2) == 0 and u16(entry, 120) == 0, "Unsafe updater file " + rel)
        require(b"settings-open-updates" in system.content("opt/steveos/frameos-smoke/scenes.json"),
                "Missing security decision controls")
        scenes = json.loads(system.content("opt/steveos/frameos-smoke/scenes.json"))
        text = json.dumps(scenes, ensure_ascii=False)
        for char in ("\u00b7", "\u00b0", "\u2014", "\u2026"):
            require(char.encode("utf-8").decode("cp1252") not in text, "Broken UTF-8 in view text")
        require("\ufffd" not in text and "Tab or arrows to move \u00b7 Enter to choose" in text,
                "Incorrect setup screen labels")
        print("OFFLINE_UI_TEXT=PASS")
        print("OFFLINE_SECURITY_UPDATES=PASS")
        print("OFFLINE_PREFERENCES=PASS")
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
        digest = hashlib.sha256(raw).hexdigest()
        require(expected_sha256 is None or digest == expected_sha256, "Unexpected factory image digest")
        gate = runpy.run_path(str(Path(__file__).with_name("dependency_security.py")))
        gate["enforce"](system, digest)
        require(runpy.run_path(str(board / "release-version.py"))["current"]() == identity,
                "Release changed during security checks")
        return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--receipt", type=Path, help="Require the matching successful factory-builder.log")
    try:
        args = parser.parse_args()
        if args.receipt is None:
            verify(args.image)
        else:
            require(args.receipt.is_file() and not args.receipt.is_symlink(), "Expected a regular log file")
            receipt = args.receipt.read_bytes()
            digest = receipt_digest(receipt)
            verify(args.image, expected_sha256=digest)
            require(receipt_digest(receipt) == digest and args.receipt.read_bytes() == receipt,
                    "Build receipt changed during verification")
            print(f"OFFLINE_RECEIPT=PASS image_sha256={digest}")
    except (VerificationError, RuntimeError, ValueError, OSError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print(f"FAIL: {type(error).__name__} during offline verification", file=sys.stderr)
        sys.exit(1)
