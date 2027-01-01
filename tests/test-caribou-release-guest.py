"""Check guest release boundaries without mounting a disk or starting a VM."""
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[1]
PROFILE = SOURCE / "image/orange-pi-4-pro"
PANEL = (SOURCE / "steve5150/templates/index.html").read_bytes()


class GuestReleaseTests(unittest.TestCase):
    def test_selected_release_and_same_day_correction(self):
        with tempfile.TemporaryDirectory() as temp:
            profile = Path(temp)
            for name in ("caribou-beta.py", "release-version.py", "test-factory-reset.py"):
                shutil.copyfile(PROFILE / name, profile / name)
            (profile / "release-history.json").write_bytes(b'[{"version":"27.01.01","build_number":1}]\n')
            panel = PANEL
            previous = None
            for version, build in (("27.01.01", 1), ("27.01.01.01", 2), ("27.06.15", 3)):
                if previous:
                    previous["advance"](version[:8], build - 1)
                brand = runpy.run_path(str(profile / "caribou-beta.py"))
                reset = runpy.run_path(str(profile / "test-factory-reset.py"))
                previous = brand["RELEASE"]
                display = f"Caribou {version} Beta"
                self.assertEqual(brand["DISPLAY"], display)
                self.assertEqual(reset["DISPLAY"], display)
                self.assertEqual(reset["REVISION"], f"caribou-beta-{version}")
                self.assertEqual(brand["CURRENT"], reset["CURRENT"])
                self.assertIn(display, brand["NATIVE_CONTROLS_VERSIONS"])
                self.assertIn(display, reset["POINTER_VERSIONS"])
                key = f"caribou-{version}-b{build}"
                self.assertEqual(brand["CURRENT"]["cache_key"], key)
                panel = brand["version_panel_assets"](panel, key)
                for file in ("steve5150.js", "steve5150.css"):
                    self.assertEqual(panel.count(f"filename='{file}', v='{key}')".encode()), 1)
                self.assertEqual(panel.count(b"v='caribou-"), 2)

    def test_ambiguous_or_missing_assets_fail(self):
        stamp = runpy.run_path(str(PROFILE / "caribou-beta.py"))["version_panel_assets"]
        for html in (PANEL + PANEL, PANEL.replace(b"steve5150.js", b"missing.js"),
                     PANEL.replace(b"steve5150.css", b"missing.css")):
            with self.assertRaises(ValueError):
                stamp(html, "test")

    def test_mismatched_profiles_stop_before_disk_operations(self):
        brand = runpy.run_path(str(PROFILE / "caribou-beta.py"))
        reset = runpy.run_path(str(PROFILE / "test-factory-reset.py"))
        with self.assertRaises(ValueError):
            brand["stage"](None, None, None, "stale")
        with patch.dict(reset["test_choice"].__globals__, command=Mock(side_effect=AssertionError)):
            for choice in ("keep", "delete"):
                with self.assertRaises(ValueError):
                    reset["test_choice"](None, None, choice, build_version="stale")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaisesRegex(FileNotFoundError, "build-version"):
                reset["lost_owner_state"](root, "photos")
            for stage in ("updates", "mimo"):
                module = runpy.run_path(str(PROFILE / stage / "stage.py"))
                self.assertIn("stage.py", module["payload"]())
                with self.assertRaisesRegex(ValueError, "offline"):
                    module["stage"](root)

    def test_guest_script(self):
        script = PROFILE / "build-factory-reset.sh"
        if os.name == "posix":
            subprocess.run(["bash", "-n", str(script)], check=True)
        shell = script.read_text(encoding="utf-8")
        for key in ("FACTORY_RELEASE=", "FACTORY_BUILD_NUMBER="):
            self.assertEqual(shell.count(key), 1)
            self.assertLess(shell.index(key), shell.index("mkdir stage-boot"))
        blocks = re.findall(r"<<'PY'\n(.*?)\nPY\n", shell, re.S)
        self.assertGreater(len(blocks), 0)
        self.assertEqual(len(blocks), shell.count("<<'PY'"))
        for body in blocks:
            compile(body, str(script), "exec")


if __name__ == "__main__":
    unittest.main()
