"""Offline guards for retiring the two ARM64 cloud packages during image assembly."""
import hashlib
from pathlib import Path
import runpy
import stat
import unittest
from unittest.mock import patch


PROFILE = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"
M = runpy.run_path(str(PROFILE / "retire-cloud-kernel.py"))
META, IMAGE = M["TARGETS"]
BOARD = M["K10"]["NEW"]
CLOUD = M["CLOUD"]


def package(pkg, version, depends=""):
    return (f"Package: {pkg}\nStatus: install ok installed\nVersion: {version}\n"
            f"Architecture: arm64\nPriority: optional\nDepends: {depends}\n\n").encode()


AFTER = package("linux-base", "1.0") + package("grub-cloud-arm64", "1.0")
BEFORE = AFTER + package(IMAGE, "6.12.117-1") + package(META, "6.12.117-1", IMAGE + " (= 6.12.117-1)")


class Inventory:
    """Subset of the read-only image API. No mounts, package commands or SSH."""

    def __init__(self):
        self.paths = {name: name for name in M["OUTPUT_FILES"] | M["OUTPUT_LINKS"]}
        self.paths["usr/lib/modules/" + BOARD + "/modules.dep"] = 30
        self.data = {M["STATUS"]: AFTER, M["APT"]: b"unrelated\n"}
        self.links = dict(M["OUTPUT_LINKS"])

    def chunks(self, name):
        yield name.encode()

    def file(self, name):
        return self.paths[name]

    def inode(self, path):
        return (stat.S_IFLNK | 0o777).to_bytes(2, "little") + bytes(38) + self.links[path].encode()

    def length(self, path):
        return len(self.links[path])

    def content(self, name):
        return self.data[name]


class KernelRetirement(unittest.TestCase):
    def setUp(self):
        self.boot, self.system = Inventory(), Inventory()
        self.ns = M["check_image"].__globals__
        self.pins = {k: hashlib.sha256(k.encode()).hexdigest() for k in M["OUTPUT_FILES"]}
        state = hashlib.sha256(self.system.data[M["APT"]]).hexdigest()
        patches = patch.dict(self.ns, OUTPUT_FILES=self.pins, APT_AFTER=state)
        patches.start()
        self.addCleanup(patches.stop)

    def test_never_target_the_host(self):
        # '/' and the current checkout are both invalid, even in a root shell.
        for root in (Path("/"), PROFILE):
            with self.subTest(root=root), self.assertRaises(ValueError):
                with patch.object(M["os"], "geteuid", return_value=0, create=True):
                    M["guard"](root)

    def test_exact_package_delta(self):
        self.assertEqual(M["plan"](BEFORE), M["STAGE"]["inventory"](AFTER))
        self.assertIn("grub-cloud-arm64", M["plan"](BEFORE))
        for wrong in (AFTER, BEFORE.replace(b"6.12.117-1", b"6.12.118-1"),
                      BEFORE.replace(b"Priority: optional", b"Priority: required"),
                      BEFORE.replace(b"optional\n", b"optional\nProtected: yes\n"),
                      BEFORE.replace(b"Depends: linux-image-", b"Depends: other-"),
                      BEFORE + package("linux-image-extra", "1")):
            with self.assertRaises(ValueError):
                M["plan"](wrong)

    def test_auto_entry_only(self):
        state = self.system.data[M["APT"]]
        entry = M["AUTO"]
        self.assertEqual(M["trim_auto"](entry + state), state)
        for bad in (state, entry * 2 + state, entry + state + b"extra"):
            with self.assertRaises(ValueError):
                M["trim_auto"](bad)

    def test_inactive_grub_package_is_distinct_from_deleted_menu(self):
        self.system.paths["var/lib/dpkg/info/grub-cloud-arm64.list"] = 42
        M["check_image"](self.boot, self.system)
        self.system.data[M["STATUS"]] = BEFORE
        with self.assertRaisesRegex(ValueError, "still installed"):
            M["check_image"](self.boot, self.system)

    def test_no_stale_copy_on_either_partition(self):
        for fs in (self.boot, self.system):
            for name in (*M["GONE"], "usr/lib/modules/" + CLOUD, "usr/lib/" + IMAGE, "vmlinuz",
                         "var/lib/dpkg/info/" + META + ".list"):
                with self.subTest(item=name), self.assertRaisesRegex(ValueError, "Stale cloud"):
                    with patch.dict(fs.paths, {name: 42}):
                        M["check_image"](self.boot, self.system)

    def test_k10_boot_bytes_and_links(self):
        for fs in (self.boot, self.system):
            for name in M["OUTPUT_LINKS"]:
                with patch.dict(fs.links, {name: "other"}), self.assertRaisesRegex(ValueError, "boot link"):
                    M["check_image"](self.boot, self.system)
            with patch.dict(fs.paths, {"boot/uImage": "wrong"}), self.assertRaisesRegex(ValueError, "boot bytes"):
                M["check_image"](self.boot, self.system)

    def test_no_stale_auto_entry_or_missing_k10_modules(self):
        with patch.dict(self.system.data, {M["APT"]: M["AUTO"]}), self.assertRaisesRegex(ValueError, "APT"):
            M["check_image"](self.boot, self.system)
        del self.system.paths["usr/lib/modules/" + BOARD + "/modules.dep"]
        with self.assertRaisesRegex(ValueError, "K10 modules"):
            M["check_image"](self.boot, self.system)

    def test_factory_order(self):
        build = (PROFILE / "build-factory-reset.sh").read_text(encoding="utf-8")
        markers = ('"$profile/os-fixes/stage.py" install', '"$profile/retire-cloud-kernel.py" install',
                   'cp -a -- "$system/boot/." "$boot/boot/"')
        positions = [build.index(key) for key in markers]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(build.count(markers[1]), 1)


if __name__ == "__main__":
    unittest.main()
