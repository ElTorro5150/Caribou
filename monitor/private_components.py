"""Read-only inventory of the private Orange Pi HEIF and Matter runtimes.

The source tree is trusted. The candidate is data only. Never import, mount or
execute anything from it. This evidence cannot clear an advisory or a release.
"""
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import runpy
import stat


POLICY = Path(__file__).resolve().parents[2] / "profile2/source/image/orange-pi-4-pro"
TOOLS = "srv/frameos/tools"
MATTER = "opt/caribou-matter"
RELEASE = "a93c3aa517a713db61e0"
CURRENT = MATTER + "/current"
NODE = f"{MATTER}/{RELEASE}/node"
RELEASE12 = "d02517968d27d650e220"
POLICY12 = POLICY
UNIT = "etc/systemd/system/caribou-matter.service"
ENABLED = "etc/systemd/system/multi-user.target.wants/caribou-matter.service"
UNIT_SHA256 = "dd3a0b3af54d371b94f2b46dbe049dee298139ee986fb35fdd6ddea129981a89"
NODE_SHA256 = "b8f5804352b9aa4f85b08680b5f0f9d98b3fa1f8962ba6666b81bc9d4e1bc04d"
NODE_VERSION = "24.24.0"
OPENSSL_VERSION = "3.5.10"
ALTERNATE_UNIT = "usr/lib/systemd/system/caribou-matter.service"
UNIT_PATHS = (UNIT, ENABLED, UNIT + ".d", ALTERNATE_UNIT, ALTERNATE_UNIT + ".d")
MAX_FILE = 16 << 20


def _require(test, reason):
    if not test:
        raise ValueError(reason)


def _regular(info):
    return stat.S_ISREG(info.st_mode) and not _reparse(info)


def _reparse(info):
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _stamp(info):
    # Windows lstat and fstat disagree about whether ctime denotes creation.
    stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    return stamp if os.name == "nt" else (*stamp, info.st_ctime_ns)


class _Directory:
    """Inspect an offline installed root. Never descend through symbolic links."""

    def __init__(self, root):
        self.root = Path(root).absolute()
        self.paths = {}
        _require(".." not in self.root.parts, "Use a normalized root path")
        for parent in (*reversed(self.root.parents), self.root):
            self._check_dir(parent)
        for name in (TOOLS, MATTER, *UNIT_PATHS, "usr/bin/flock"):
            path = self.root
            for part in name.split("/"):
                self._check_dir(path)
                path /= part
                try:
                    info = path.lstat()
                except FileNotFoundError:
                    break
            else:
                self._visit(path, info)

    @staticmethod
    def _check_dir(path):
        info = path.lstat()
        _require(stat.S_ISDIR(info.st_mode) and not _reparse(info),
                 f"Expected a real directory at {path}. Inspect the link or mount.")

    def _visit(self, path, info):
        name = path.relative_to(self.root).as_posix()
        self.paths[name] = info
        if stat.S_ISDIR(info.st_mode):
            self._check_dir(path)
            for child in path.iterdir():
                self._visit(child, child.lstat())

    def is_dir(self, name):
        return stat.S_ISDIR(self.paths[name].st_mode)

    def link(self, name):
        _require(stat.S_ISLNK(self.paths[name].st_mode), f"Expected a symlink at {name}")
        return os.readlink(self.root / name)

    def content(self, name, limit=MAX_FILE):
        info = self.paths[name]
        _require(_regular(info) and info.st_size <= limit, f"Check file type and size of {name}")
        with (self.root / name).open("rb") as handle:
            _require(_stamp(info) == _stamp(os.fstat(handle.fileno())), f"{name} changed before read")
            data = handle.read(info.st_size + 1)
            _require(len(data) == info.st_size and _stamp(info) == _stamp(os.fstat(handle.fileno())),
                     f"{name} changed during read")
            return data


class _Partition:
    """Adapt the existing verified image reader without extracting any files."""

    def __init__(self, fs):
        self.fs = fs
        fs.inventory()
        self.paths = fs.paths

    def is_dir(self, name):
        return stat.S_ISDIR(int.from_bytes(self.fs.inode(self.paths[name])[:2], "little"))

    def link(self, name):
        number = self.paths[name]
        entry = self.fs.inode(number)
        length = self.fs.length(number)
        _require(stat.S_ISLNK(int.from_bytes(entry[:2], "little")) and 0 < length <= 60,
                 f"Expected a short symlink at {name}")
        return entry[40:40 + length].decode("ascii")

    def content(self, name, limit=MAX_FILE):
        number = self.fs.file(name)
        _require(self.fs.length(number) <= limit, f"Unexpected file size for {name}")
        return b"".join(self.fs.chunks(number))


PRELOAD = "49acee8e10bcf201a125"
MATTER_PROFILES = {
    RELEASE12: {
        "members": 27819, "scripts": 6586, "unit": UNIT_SHA256,
        "tree": "b09c70fa81b5b519e6285351bb658d452546294d1477d11bac0855cb1772b37d",
        "js": "753213103b04a8e921a24480bc53d36c8a27aba389b6a906cc5c92048932bdab",
    },
    PRELOAD: {
        "members": 27821, "scripts": 6587,
        "unit": "36d0fd553ef24c1a11faaa2a9bf605620b2756a8ec41579edb649b4416aac493",
        "tree": "9223bd846e1a22e17f3df04a28c0d479a3d5e5219092f2e6ca7b9586e3cdee4c",
        "js": "c49f06c590d9f08d807392a65627d02cb0708c916e2981de859ee815ed5f62ea",
    },
}
MATTER_PACKAGE = "38972a654033957fa18306e96f42b3d16359e78dc9dc4142c42bd689b1b1cf56"
MATTER_LOCK = "91a85f1b559b5dd06bcc8acf9196d403b556c62a159fb2870fe5b129fffc8029"


def _matter_manifest(values):
    return hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _check_exposure(markers, release):
    direct, loopback, redirect, captured = markers
    _require(release in MATTER_PROFILES, "Unreviewed release")
    guarded = {"local-fetch.mjs"} if release == PRELOAD else set()
    _require(direct == loopback == {"actions.js"}, "Unexpected local HTTP caller")
    _require(redirect == {"actions.js"} | guarded, "Unexpected redirect guard location")
    _require(captured == guarded, "Unexpected global fetch capture")


def _matter_members(tree, release, node):
    """Match the entire installed release, including scripts and all dependency files."""
    spec = MATTER_PROFILES[release]
    prefix = f"{MATTER}/{release}/"
    expected = {"package.json": MATTER_PACKAGE, "package-lock.json": MATTER_LOCK, "node": NODE_SHA256}
    if release == PRELOAD:
        expected.update({
            "local-fetch.mjs": "f54bf4a223f75374fb88bc64173d5b687888babba9d5e7ebc451bdc6a3144a65",
            "config.json": "ca3d163bab055381827226140568f3bef7eaac187cebd76878e0b63e9e442356",
        })
    members, scripts = {}, {}
    direct, loopback, redirect, captured = set(), set(), set(), set()
    for path in tree.paths:
        if not path.startswith(prefix) or tree.is_dir(path):
            continue
        key = path[len(prefix):]
        _require(len(members) < spec["members"], "Extra Matter files")
        _require(not key.endswith((".node", ".so", ".wasm", ".dll")), "Unexpected native module")
        body = node if key == "node" else tree.content(path)
        members[key] = hashlib.sha256(body).hexdigest()
        if key in expected:
            _require(members[key] == expected[key], f"Changed Matter input {key}")
        if not key.endswith((".js", ".mjs", ".cjs")):
            continue
        scripts[key] = members[key]
        if b"redirect" in body and re.search(rb"""redirect:\s*['"]error['"]""", body):
            redirect.add(key)
        if b"http://127.0.0.1:8787/" in body or b"http://127.0.0.1:8788/" in body:
            loopback.add(key)
        if "/" not in key:
            if re.search(rb"""\bfetch\s*\(|['"](?:node:)?(?:undici|http2)['"]""", body, re.I):
                direct.add(key)
            if b"globalThis.fetch" in body:
                captured.add(key)
    _require(set(expected) <= members.keys(), "Missing Matter inputs")
    _check_exposure((direct, loopback, redirect, captured), release)
    _require(len(members) == spec["members"] and len(scripts) == spec["scripts"], "Matter count mismatch")
    _require(_matter_manifest(scripts) == spec["js"], "Matter JavaScript changed")
    _require(_matter_manifest(members) == spec["tree"], "Matter runtime changed")
    return dict(spec)


def _inspect(tree, profile, *, expected_release=RELEASE12):
    # The HEIF policy already pins origin.json, all companion libraries, the
    # decoder and plugin, the launcher and the redistribution notices.
    paths = tree.paths
    _require(profile in ("system", "recovery"), "Choose profile 'system' or 'recovery'")
    roots = {p for p in paths if p in UNIT_PATHS or p == MATTER
             or p.startswith(TOOLS + "/") or p.startswith(MATTER + "/")}
    if profile == "recovery":
        _require(not roots, f"Unexpected private component in recovery at {min(roots, default='')}")
        return {"profile": profile, "files": {}}

    _require(CURRENT in roots, "Missing active Matter link")
    release = tree.link(CURRENT)
    _require(release == expected_release and release in MATTER_PROFILES, "Wrong Matter release")
    unit_pin = MATTER_PROFILES[release]["unit"]
    binary = f"{MATTER}/{release}/node"
    decoder_policy = POLICY12
    _require(hashlib.sha256((decoder_policy/"heif_security.py").read_bytes()).hexdigest()
                 == "875447acd73cbc039514d472cbad583d6c3db8cd572c009ca04e4b95f198e851",
                 "Unknown decoder verification profile")
    policy = runpy.run_path(str(decoder_policy / "heif_security.py"))
    manifest = (decoder_policy / "heif-components.json").read_bytes()
    pins = policy["_manifest"](manifest)["files"]
    prefix, launcher = policy["PREFIX"], policy["WRAPPER"]
    expected = {prefix + name: digest for name, digest in pins.items()}
    expected[launcher] = policy["WRAPPER_SHA256"]
    expected["usr/bin/flock"] = "27b9fb0c1691e39498cefc4fe2fba863ef71fa13be1a86056ea8cff5fc06840a"
    expected.update({binary: NODE_SHA256, UNIT: unit_pin})
    required = set(expected) | {CURRENT, ENABLED}
    absent = sorted(required - paths.keys())
    _require(not absent, "Missing required private component(s): " + ", ".join(absent))
    for name in sorted(roots):
        if name in required or name == MATTER or name == f"{MATTER}/{release}":
            continue
        if name == prefix.rstrip("/") or name.startswith(prefix):
            continue  # check_installed checks every entry inside this exact prefix.
        if name.startswith(f"{MATTER}/{release}/"):
            if name.rsplit("/", 1)[1] not in ("node", "nodejs") or tree.is_dir(name):
                continue
        raise ValueError(f"Unexpected private path {name}. Review duplicate bundles or service overrides.")
    _require(tree.link(CURRENT) == release, f"Wrong {CURRENT} target. Review active Matter release.")
    _require(tree.link(ENABLED) == "../caribou-matter.service", f"Wrong service target at {ENABLED}")
    versions = policy["check_installed"](manifest, tree)
    _require(hashlib.sha256(tree.content(UNIT)).hexdigest() == unit_pin,
             f"Changed {UNIT}. Verify which Matter binary is started.")
    node = tree.content(binary, 128 << 20)
    _require(hashlib.sha256(node).hexdigest() == NODE_SHA256,
             f"Changed {binary}. Re-identify and review Node and its embedded OpenSSL before re-pinning.")
    _require(f"v{NODE_VERSION}\0".encode() in node and f"OpenSSL {OPENSSL_VERSION} ".encode() in node,
             f"Version markers disagree with reviewed Node and OpenSSL pins in {binary}")
    return {"profile": profile, "files": expected, "matter_current": release,
            "matter_baseline": _matter_members(tree, release, node),
            "node_version": NODE_VERSION, "openssl_version": OPENSSL_VERSION,
            "heif_version": versions["libheif1"], "heif_packages": versions}


def inspect_directory(root: Path, profile="system", *, expected_release=RELEASE12) -> dict:
    """Check an installed directory. A recovery tree alone cannot verify the reset seed."""
    try:
        return _inspect(_Directory(root), profile, expected_release=expected_release)
    except (OSError, KeyError, ValueError, RecursionError) as exc:
        raise ValueError(f"Verify the installed {profile} tree and private component pins: {exc}") from exc


def inspect_image(image: Path, expected_sha256: str, additional_check=None, *, expected_release=RELEASE12) -> dict:
    """Bind to the full image, validate both roots and prove the reset seed is identical."""
    _require(isinstance(expected_sha256, str) and re.fullmatch(r"[a-fA-F0-9]{64}", expected_sha256),
             "Supply the expected whole-image SHA-256 as 64 hexadecimal digits")
    image = Path(image)
    try:
        info = image.lstat()
        _require(_regular(info) and info.st_size > 0, "Expected a regular, nonempty raw image")
        _require(hashlib.sha256((POLICY / "verify-beta-image.py").read_bytes()).hexdigest() == "67780d7809c04c72f389678d1d255818c1c7d8c12db3208d28fefc9fb607f85f", "RC3 verifier changed")
        reader = runpy.run_path(str(POLICY / "verify-beta-image.py"))
        with image.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as raw:
            _require(_stamp(info) == _stamp(os.fstat(handle.fileno())), "Image changed before read")
            digest = hashlib.sha256(raw).hexdigest()
            _require(digest == expected_sha256.lower(), "Image SHA-256 mismatch. Check the selected build.")
            _, system, recovery = reader["partitions"](raw)
            active_view, rescue_view = _Partition(system), _Partition(recovery)
            result = _inspect(active_view, "system", expected_release=expected_release)
            if additional_check is not None:
                result["matter_version"] = additional_check(system)
            _inspect(rescue_view, "recovery")
            result["heif_enc_absent"] = all(not any(p.rsplit("/",1)[-1] == "heif-enc"
                                                    for p in fs.paths) for fs in (active_view,rescue_view))
            # Both reset modes consume this manifest. compare_recovery compares
            # every seed byte against the active filesystem and verifies its hash.
            reader["compare_recovery"](system, recovery)
            seed = json.loads(recovery.content(reader["PRISTINE"][:-4] + ".json"))["sha256"]
            _require(_stamp(info) == _stamp(os.fstat(handle.fileno())) == _stamp(image.lstat()),
                     "Image changed during inspection. Rerun on the completed build.")
            return {**result, "image_sha256": digest, "system_sha256": seed,
                    "seed_sha256": seed, "recovery_checked": True}
    except Exception as exc:
        raise ValueError(f"Check raw image, private runtime pins and factory seed: {exc}") from exc
