"""Exercise the dependency projection without mounting a disk or running Syft."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import runpy
import stat
import tempfile
import unittest
from unittest.mock import patch


BOARD = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"
inventory = runpy.run_path(str(BOARD / "dependency_inventory.py"))


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.required = Counter()
        self.paths = {}

    # Simulate the small subset of the offline filesystem reader used here.
    def content(self, path):
        return self.paths[path]

    def file(self, path):
        return self.paths[path]

    def chunks(self, data):
        yield data

    def length(self, data):
        return len(data)

    def inode(self, target):
        return stat.S_IFLNK.to_bytes(2, "little") + bytes(38) + target

    def test_no_host_path_or_duplicate_writes(self):
        for path in ("../x", "/x", "a//b", "a/./b", "C:/x", "SUB\\x", "NUL.json", "x:stream"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                inventory["write"](self.root, path, b"x")
        inventory["write"](self.root, "keep", b"first")
        with self.assertRaises(FileExistsError):
            inventory["write"](self.root, "keep", b"second")
        with self.assertRaises(ValueError):
            inventory["stage"](self, {}, self.root)
        self.assertEqual((self.root / "keep").read_bytes(), b"first")

    def test_private_system_overlap(self):
        self.paths["usr/lib/os-release"] = b"ID=debian\nVERSION_CODENAME=trixie\n"
        self.paths["var/lib/dpkg/status"] = b"".join(
            b"Package: " + name + b"\nStatus: install ok installed\nVersion: 1\n\n"
            for name in (b"libc6", b"python3", b"caddy", b"tailscale", b"libwebp7"))
        private = dict.fromkeys(inventory["PRIVATE_SOURCES"], "1")
        inventory["debian"](self, private, self.root, self.required)
        self.assertEqual(self.required["deb", "libwebp7", "1"], 2)
        status = (self.root / "var/lib/dpkg/status").read_text()
        for source in ("libheif", "libwebp", "libde265"):
            self.assertIn(f"Source: {source}\n", status)

    def test_duplicate_python_versions_and_no_owner_files(self):
        for section, essentials in inventory["PYTHON_ROOTS"].items():
            for name in essentials | {"typing_extensions"}:
                directory = inventory["APP"] + f"{section}/{name}-1.0.dist-info"
                self.paths[directory] = b""
                self.paths[directory + "/METADATA"] = f"Name: {name}\nVersion: 1.0\n".encode()
        self.paths["private/owner"] = b"owner"
        inventory["python_packages"](self, self.root, self.required)
        self.assertEqual(self.required["python", "typing-extensions", "1.0"], 2)
        self.assertFalse((self.root / "private").exists())

    def test_missing_python_runtime(self):
        with self.assertRaisesRegex(ValueError, "arm64-runtime"):
            inventory["python_packages"](self, self.root, self.required)

    def test_matter_rejects_unsafe_link(self):
        self.paths[inventory["MATTER"] + "current"] = b"../" + b"0"*17
        with self.assertRaisesRegex(ValueError, "release link"):
            inventory["matter"](self, self.root, self.required)

    def test_npm_version_mismatch_and_node_pin(self):
        target = "0"*20
        prefix = inventory["MATTER"] + target + "/"
        self.paths[inventory["MATTER"] + "current"] = target.encode()
        app = {"name": "caribou-matter", "dependencies": {"@matter/main": "1", "qrcode": "2"}}
        lock = {"lockfileVersion": 3, "name": app["name"], "packages": {"": app}}
        for name, version in app["dependencies"].items():
            directory = "node_modules/" + name
            lock["packages"][directory] = {"version": version}
            self.paths[prefix + directory + "/package.json"] = json.dumps(
                {"name": name, "version": version}).encode()
        self.paths[prefix + "package.json"] = json.dumps(app).encode()
        self.paths[prefix + "package-lock.json"] = json.dumps(lock).encode()
        self.paths[prefix + "node"] = b"unreviewed"
        check = inventory["matter"]
        with self.assertRaisesRegex(ValueError, "Node runtime"):
            check(self, self.root, self.required)
        with patch.dict(check.__globals__, NODE_SHA256=hashlib.sha256(b"unreviewed").hexdigest()):
            check(self, self.root / "good", Counter())
        self.paths[prefix + "node_modules/qrcode/package.json"] = b'{"name":"qrcode","version":"3"}'
        with self.assertRaisesRegex(ValueError, "manifest mismatch"):
            check(self, self.root / "bad", Counter())
        del self.paths[prefix + "node_modules/qrcode/package.json"]
        with self.assertRaisesRegex(ValueError, "differ from"):
            check(self, self.root / "missing", Counter())


if __name__ == "__main__":
    unittest.main()
