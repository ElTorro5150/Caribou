"""Install a verified Caribou Matter release on an ARM64 root. Never package owner state."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile

UNIT = "caribou-matter.service"
NODE = "node-linux-arm64-24.24.0.tgz"
NODE_SHA = "0d3ea9c292fb3bb66eac4ab36ae3faf70f195c352874fff273b9cbaa8f91cdf8"
CODE = ("actions.js", "screen.js", "panel.js", "service.js", "local-fetch.mjs", "config.json", "package.json", "package-lock.json")


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def unpack(archive, dest, prefix):
    with tarfile.open(archive, "r:gz") as source:
        for entry in source:
            if not entry.name.startswith(prefix) or not entry.isfile():
                continue
            if ".." in Path(entry.name).parts or entry.name.startswith("/"):
                raise ValueError("Unsafe dependency")
            rel = "node" if prefix == "package/bin/node" else entry.name
            path = dest / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as file:
                shutil.copyfileobj(source.extractfile(entry), file)
            path.chmod(0o755 if rel == "node" else 0o644)


def publish(path, contents):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
        out.write(contents)
    os.chmod(out.name, 0o644)
    os.replace(out.name, path)


def install(root, payload):
    """Caller authenticates the whole package and stops a live service before activating."""
    payload = Path(payload)
    if sha(payload / NODE) != NODE_SHA:
        raise ValueError("Wrong Node runtime")
    manifest = json.loads((payload / "matter.json").read_text())
    expected = (*CODE, UNIT, "modules.tgz")
    if manifest != {name:sha(payload / name) for name in expected}:
        raise ValueError("Matter manifest mismatch")
    base = Path(root) / "opt/caribou-matter"
    units = Path(root) / "etc/systemd/system"
    base.mkdir(mode=0o755, parents=True, exist_ok=True)
    base.chmod(0o755)
    active = base / "current"
    release = base / sha(payload / "matter.json")[:20]
    if not release.exists():
        with tempfile.TemporaryDirectory(dir=base) as folder:
            work = Path(folder) / "install"
            work.mkdir()
            unpack(payload / NODE, work, "package/bin/node")
            unpack(payload / "modules.tgz", work, "node_modules/")
            for name in CODE:
                publish(work / name, (payload / name).read_bytes())
            for pkg,version in json.loads((work / "package.json").read_bytes())["dependencies"].items():
                if json.loads((work / "node_modules" / pkg / "package.json").read_bytes())["version"] != version:
                    raise ValueError("Dependency version mismatch")
            for parent, _, _ in os.walk(work):
                os.chmod(parent, 0o755)
            work.rename(release)
    if not release.is_dir() or release.is_symlink() or any(sha(release / n)!=manifest[n] for n in CODE):
        raise ValueError("Unexpected existing release")
    publish(units / UNIT, (payload / UNIT).read_bytes())
    link = units / "multi-user.target.wants" / UNIT
    if not link.is_symlink():
        link.symlink_to("../" + UNIT)
    elif os.readlink(link) != "../" + UNIT:
        raise ValueError("Unexpected enablement link")
    with tempfile.TemporaryDirectory(dir=base) as folder:
        tmp = Path(folder) / "new"
        tmp.symlink_to(release.name)
        os.replace(tmp, active)
    return release


if __name__ == "__main__":
    import sys
    print(install(Path(sys.argv[1]), Path(__file__).resolve().parent))
