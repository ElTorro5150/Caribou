"""Project package metadata from a verified, unmounted Orange Pi image for Syft."""

from collections import Counter
from email.parser import BytesHeaderParser
import hashlib
import json
import re
import stat


APP = "srv/frameos/steve5150/app/"
MATTER = "opt/caribou-matter/"
NODE_VERSION = "24.24.0"
NODE_SHA256 = "b8f5804352b9aa4f85b08680b5f0f9d98b3fa1f8962ba6666b81bc9d4e1bc04d"
PRIVATE_SOURCES = {
    "libde265-0": "libde265",
    "libheif1": "libheif",
    "libheif-examples": "libheif",
    "libheif-plugin-libde265": "libheif",
    "libsharpyuv0": "libwebp",
    "libwebp7": "libwebp",
    "libwebpmux3": "libwebp",
}
PYTHON_ROOTS = {
    "arm64-runtime": {"flask", "gunicorn", "pillow", "webauthn"},
    "calendar-deps": {"icalendar", "recurring-ical-events"},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def output(root, path):
    # Never mirror arbitrary image paths, ACLs, links or execute bits onto the host.
    parts = path.split("/")
    for part in parts:
        require(re.fullmatch(r"[a-zA-Z0-9_@][a-zA-Z0-9_.+@-]*", part)
                and not part.endswith(".")
                and not re.match(r"(?:con|aux|prn|nul|com[0-9]|lpt[0-9])(?:\.|$)", part, re.I),
                "Unsafe scan path")
    target = root.joinpath(*parts)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target.open("xb")


def write(root, path, data):
    with output(root, path) as stream:
        stream.write(data)


def binary(fs, root, path, expected=None):
    number = fs.file(path)
    require(0 < fs.length(number) <= 256 * 1024**2, "Unexpected binary size")
    digest = hashlib.sha256()
    with output(root, path) as stream:
        for chunk in fs.chunks(number):
            digest.update(chunk)
            stream.write(chunk)
        require(stream.tell() == fs.length(number), "Incomplete binary")
    if expected:
        require(digest.hexdigest() == expected, "Unreviewed Node runtime")


def debian(fs, private_packages, root, required):
    release = fs.content("usr/lib/os-release")
    require(b"ID=debian" in release.splitlines() and b"VERSION_CODENAME=trixie" in release.splitlines(),
            "Expected Debian trixie security coverage")
    write(root, "etc/os-release", release)
    path = "var/lib/dpkg/status"
    status = fs.content(path).decode("utf-8").rstrip("\n") + "\n\n"
    installed = set()
    for record in status.strip().split("\n\n"):
        fields = dict(re.findall(r"^([A-Za-z0-9-]+): (.*)$", record, re.M))
        if fields["Status"].endswith(" ok installed"):
            name, version = fields["Package"], fields["Version"]
            require(name and version, "Invalid dpkg entry")
            required["deb", name, version] += 1
            installed.add(name)
    require({"libc6", "python3", "caddy", "tailscale"} <= installed, "Incomplete dpkg database")
    require(private_packages.keys() == PRIVATE_SOURCES.keys(), "Incomplete private HEIF inventory")
    # These packages were extracted privately. Keep duplicate system copies visible.
    for name, version in sorted(private_packages.items()):
        require(re.fullmatch(r"[0-9][a-zA-Z0-9.+:~-]*", version), "Invalid HEIF package version")
        required["deb", name, version] += 1
        status += (f"Package: {name}\nStatus: install ok installed\nArchitecture: arm64\n"
                   f"Source: {PRIVATE_SOURCES[name]}\nVersion: {version}\nDescription: Private package\n\n")
    write(root, path, status.encode("utf-8"))


def normalized(name):
    return re.sub(r"[-_.]+", "-", name.lower())


def python_packages(fs, root, required):
    for location, essentials in PYTHON_ROOTS.items():
        prefix = APP + location + "/"
        seen = set()
        for directory in sorted(p for p in fs.paths if p.startswith(prefix) and p.endswith(".dist-info")):
            name_version = directory.removeprefix(prefix).removesuffix(".dist-info")
            require("/" not in name_version, "Unexpected nested Python package")
            path = directory + "/METADATA"
            data = fs.content(path)
            headers = BytesHeaderParser().parsebytes(data)
            require(len(headers.get_all("Name", [])) == len(headers.get_all("Version", [])) == 1,
                    "Missing or ambiguous Python metadata")
            name, version = normalized(headers["Name"]), headers["Version"]
            dirname, _, dirversion = name_version.rpartition("-")
            require(name and version and normalized(dirname) == name and dirversion == version and name not in seen,
                    "Python package metadata mismatch")
            seen.add(name)
            required["python", name, version] += 1
            write(root, path, data)
        require(essentials <= seen, f"Incomplete Python inventory in {location}")


def matter(fs, root, required):
    # Read the short ext4 link as data and accept only the single installed release.
    number = fs.paths[MATTER + "current"]
    inode = fs.inode(number)
    require(stat.S_ISLNK(int.from_bytes(inode[:2], "little")) and fs.length(number) == 20,
            "Missing Matter release link")
    release = inode[40:60].decode("ascii")
    require(re.fullmatch("[0-9a-f]{20}", release), "Invalid Matter release link")
    prefix = MATTER + release + "/"
    require({p for p in fs.paths if p.startswith(MATTER) and p.endswith("/package-lock.json")}
            == {prefix + "package-lock.json"}, "Expected one Matter installation")

    def read_json(path):
        data = fs.content(prefix + path)
        write(root, prefix + path, data)
        return json.loads(data)

    app = read_json("package.json")
    lock = read_json("package-lock.json")
    packages = lock["packages"]
    require(lock["lockfileVersion"] == 3 and lock["name"] == packages[""]["name"]
            == app["name"] == "caribou-matter" and packages[""]["dependencies"] == app["dependencies"]
            and {"@matter/main", "qrcode"} <= app["dependencies"].keys(), "Invalid Matter lockfile")
    required["npm", app["name"], app.get("version", "UNKNOWN")] += 1
    manifests = {p[len(prefix):-len("/package.json")] for p in fs.paths if p.startswith(prefix)
                 and re.fullmatch(r"(?:node_modules/(?:@[^/]+/)?[^/]+/)+package\.json", p[len(prefix):])}
    require(manifests == packages.keys() - {""}, "Installed npm packages differ from the lockfile")
    for name, version in app["dependencies"].items():
        require(packages["node_modules/" + name]["version"] == version, "Matter dependency mismatch")
    for directory in sorted(manifests):
        pkg = read_json(directory + "/package.json")
        name, version = pkg["name"], pkg["version"]
        require(name == directory.split("node_modules/")[-1] and version
                and version == packages[directory]["version"], "Installed npm manifest mismatch")
        required["npm", name, version] += 1
    binary(fs, root, prefix + "node", NODE_SHA256)
    required["binary", "node", NODE_VERSION] += 1


def stage(fs, private_packages, root):
    """Stage in an empty private temp directory and return required Syft multiplicities."""
    require(root.is_dir() and not root.is_symlink()
            and not (getattr(root.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            and not any(root.iterdir()),
            "Expected an empty scan directory")
    required = Counter()
    debian(fs, private_packages, root, required)
    python_packages(fs, root, required)
    matter(fs, root, required)
    for path in ("usr/bin/caddy", "usr/bin/tailscale", "usr/sbin/tailscaled"):
        binary(fs, root, path)
    return required
