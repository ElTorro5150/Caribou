"""Offline regression checks for the Orange Pi decoder release policy."""

from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
import zipfile


ROOT = Path(__file__).resolve().parents[1]
GATE = runpy.run_path(str(ROOT / "image/orange-pi-4-pro/heif_security.py"))
PREFIX = GATE["PREFIX"]
WRAPPER = GATE["WRAPPER"]
check_bundle = GATE["check_bundle"]
check_installed = GATE["check_installed"]


class Image:
    """Ext4 reader contract. None represents an entry that isn't a regular file."""

    def __init__(self, files):
        self.paths = {PREFIX + path: data for path, data in files.items()}
        self.paths.update({PREFIX + d: None for d in ("bin", "lib", "plugins", "licenses")})
        self.paths[WRAPPER] = (ROOT / "admin/heif-converter/heif-convert").read_bytes().replace(
            b"\r\n", b"\n")

    def content(self, path):
        if self.paths.get(path) is None:
            raise ValueError("Expected a regular file")
        return self.paths[path]


class HeifTests(unittest.TestCase):
    def setUp(self):
        self.packages = {name: {"architecture": "arm64", "version": GATE["HEIF_VERSION"]
                                if name in GATE["HEIF_PACKAGES"] else "1.0"}
                         for name in sorted(GATE["PACKAGES"])}
        elf = b"\x7fELF\x02\x01" + bytes(12) + b"\xb7\x00"
        self.files = {path: elf for path in ("bin/heif-dec", "lib/libheif.so.1",
                                             "plugins/libheif-libde265.so")}
        self.files.update({"licenses/" + name: b"license" for name in self.packages})

    def fixture(self):
        self.files["origin.json"] = json.dumps({"packages": self.packages}).encode()
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            for name, data in self.files.items():
                archive.writestr(name, data)
        raw = output.getvalue()
        spec = {"board": "orange-pi-4-pro", "schema": 1, "version": GATE["HEIF_VERSION"],
                "files": {path: sha256(data).hexdigest() for path, data in self.files.items()},
                "zipSha256": sha256(raw).hexdigest()}
        return json.dumps(spec, sort_keys=True, separators=(",", ":")).encode(), raw

    def approve_fixture(self):
        manifest, raw = self.fixture()
        self.enterContext(patch.dict(check_bundle.__globals__,
                                     MANIFEST_SHA256=sha256(manifest).hexdigest()))
        return manifest, raw

    def test_matching_versions_and_wrapper(self):
        manifest, raw = self.approve_fixture()
        expected = {name: info["version"] for name, info in self.packages.items()}
        self.assertEqual(len(expected), 7)
        self.assertEqual(check_bundle(manifest + b"\r\n", raw), expected)
        self.assertEqual(check_installed(manifest, Image(self.files)), expected)

    def test_old_or_unreviewed_version_and_self_consistent_repin(self):
        manifest, raw = self.fixture()
        for version in ("1.23.6-2~deb13u1", "99.0", GATE["HEIF_VERSION"]):
            spec = json.loads(manifest)
            spec["version"] = version
            with self.subTest(version=version), self.assertRaises(ValueError):
                check_bundle(json.dumps(spec).encode(), raw)

    def test_archive_tampering(self):
        manifest, raw = self.approve_fixture()
        with self.assertRaises(ValueError):
            check_bundle(manifest, raw + b"changed")

    def test_mixed_package_versions_or_wrong_architecture(self):
        for name in GATE["HEIF_PACKAGES"]:
            with self.subTest(name=name), patch.dict(self.packages[name], version="1.23.6"):
                with self.assertRaisesRegex(ValueError, "architecture or version"):
                    check_bundle(*self.approve_fixture())
        self.packages["libde265-0"]["architecture"] = "amd64"
        with self.assertRaisesRegex(ValueError, "architecture or version"):
            check_bundle(*self.approve_fixture())

    def test_missing_package_and_wrong_elf_target(self):
        with patch.dict(self.packages):
            del self.packages["libwebp7"]
            with self.assertRaisesRegex(ValueError, "package inventory"):
                check_bundle(*self.approve_fixture())
        self.files["bin/heif-dec"] = self.files["bin/heif-dec"][:-2] + b"\x3e\x00"
        with self.assertRaisesRegex(ValueError, "ARM64 HEIF binary"):
            check_bundle(*self.approve_fixture())

    def test_missing_extra_replaced_and_symlinked_files(self):
        manifest, _ = self.approve_fixture()
        lib = PREFIX + "lib/libheif.so.1"
        for name, data in ((WRAPPER, b"changed"), (lib, b"wrong"),
                           (lib, None), (PREFIX + "plugins/unknown.so", None),
                           (PREFIX + "bin/unexpected", b"extra")):
            image = Image(self.files)
            image.paths[name] = data
            with self.subTest(path=name, data=data), self.assertRaises(ValueError):
                check_installed(manifest, image)
        image = Image(self.files)
        del image.paths[lib]
        with self.assertRaisesRegex(ValueError, "file inventory"):
            check_installed(manifest, image)


if __name__ == "__main__":
    unittest.main()
