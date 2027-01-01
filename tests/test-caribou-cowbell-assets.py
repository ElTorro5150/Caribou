"""Exercise the production quotes without a speaker, disk image or owner data."""
import hashlib
import io
from pathlib import Path
import runpy
import stat
import struct
import tarfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "image/orange-pi-4-pro"
BELL = runpy.run_path(str(PROFILE / "cowbell/stage.py"))
AUDIO = runpy.run_path(str(PROFILE / "caribou-cowbell.py"))
BUILD = runpy.run_path(str(ROOT / "build/run-caribou-beta4.py"))
VERIFY = runpy.run_path(str(PROFILE / "verify-beta-image.py"))
QUOTES = tuple(f"quote-{i:02d}.wav" for i in range(1, 11))
TARGET = "usr/local/share/caribou/cowbell"


class MockImage:
    """Small ext4 store for exercising the actual release verifier."""
    def __init__(self, data=None):
        self.paths = {}
        self.nodes = {}
        self.data = {}
        if data:
            parents = [p.as_posix() for p in Path(TARGET).parents if p != Path(".")]
            for key in (*parents, TARGET, *(TARGET + "/" + n for n in QUOTES)):
                node = bytearray(256)
                self.paths[key] = len(self.paths) + 1
                self.nodes[self.paths[key]] = node
                if key == TARGET or key in parents:
                    struct.pack_into("<H", node, 0, stat.S_IFDIR | 0o755)
                else:
                    struct.pack_into("<H", node, 0, stat.S_IFREG | 0o644)
                    struct.pack_into("<H", node, 26, 1)
                    self.data[key] = data[key.split("/")[-1]]

    def content(self, name):
        return self.data[name]

    def inode(self, number):
        return self.nodes[number]


class QuoteAssets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = BELL["payload"]()

    def test_release_roundtrip(self):
        self.assertEqual(set(self.files), {"stage.py", "SHA256SUMS", *QUOTES})
        self.assertEqual(AUDIO["CLIPS"].as_posix(), "/" + TARGET)
        data = {"cowbell/" + name: value for name, value in self.files.items()}
        with tarfile.open(fileobj=io.BytesIO(BUILD["pack_inputs"](data)), mode="r:gz") as archive:
            self.assertCountEqual(archive.getnames(), data)
            for path in data:
                expected = (PROFILE / path).read_bytes()
                if not path.endswith(".wav"):
                    expected = expected.replace(b"\r\n", b"\n")
                self.assertEqual(archive.extractfile(path).read(), expected)

    def test_installed_player_handles_all_ten(self):
        clips = PROFILE / "cowbell"
        audio = {hashlib.sha256(AUDIO["read_clip"](clips / name)).digest() for name in QUOTES}
        self.assertEqual(len(audio), 10)

    def test_missing_and_altered_assets_rejected(self):
        def check(files):
            with patch.dict(BELL["payload"].__globals__, read_source=files.__getitem__):
                BELL["payload"]()
        # An extra private recording may never enter the archive.
        files = {**self.files, "personal.wav": b"unapproved owner audio"}
        with patch.dict(BELL["payload"].__globals__, read_source=files.__getitem__):
            self.assertEqual(BELL["payload"](), self.files)
        for name in ("SHA256SUMS", *QUOTES):
            files = dict(self.files)
            original = files.pop(name)
            with self.subTest(missing=name), self.assertRaises(KeyError):
                check(files)
            files[name] = original[:-1] + bytes([original[-1] ^ 1])
            with self.subTest(changed=name), self.assertRaises(ValueError):
                check(files)
        files = dict(self.files)
        files[QUOTES[0]] = files[QUOTES[1]]
        files["SHA256SUMS"] = b"".join(
            f"{hashlib.sha256(files[name]).hexdigest()}  {name}\n".encode() for name in QUOTES)
        with self.assertRaisesRegex(ValueError, "manifest"):
            check(files)

    def test_offline_verifier_checks_exact_inventory_and_metadata(self):
        def check(system, boot=None, rescue=None):
            VERIFY["check_cowbell"](system, boot or MockImage(), rescue or MockImage(), BELL)
        error = VERIFY["VerificationError"]
        system = MockImage(self.files)
        check(system)
        with self.assertRaises(error):
            check(system, boot=system)
        with self.assertRaises(error):
            check(system, rescue=system)
        path = TARGET + "/" + QUOTES[0]
        with patch.dict(system.paths, {TARGET + "/private.wav": 16}), self.assertRaises(error):
            check(system)
        with patch.dict(system.paths), self.assertRaises(error):
            del system.paths[path]
            check(system)
        broken = MockImage(self.files)
        broken.inode(broken.paths["usr/local/share/caribou"])[0] &= ~1
        with self.assertRaisesRegex(error, "Inaccessible"):
            check(broken)
        with patch.dict(system.data, {path: self.files[QUOTES[1]]}), self.assertRaises(error):
            check(system)
        for offset in (0, 2, 24, 26, 120, 122):
            damaged = MockImage(self.files)
            damaged.inode(damaged.paths[path])[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(error):
                check(damaged)

    def test_install_only_on_offline_root_and_reset_verification(self):
        with self.assertRaisesRegex(ValueError, "offline"):
            BELL["stage"](PROFILE, True)
        shell = (PROFILE / "build-factory-reset.sh").read_text(encoding="utf-8")
        self.assertLess(shell.index('"$profile/cowbell/stage.py" install "$system"'),
                        shell.index("pristine-root.img"))
        self.assertIn("--exclude='/" + TARGET + "'", shell)
        reset = (PROFILE / "test-factory-reset.py").read_text(encoding="utf-8")
        self.assertIn('str(PROFILE / "cowbell/stage.py"), "verify"', reset)
        self.assertIn('(quotes / "quote-01.wav").unlink()', reset)


if __name__ == "__main__":
    unittest.main()
