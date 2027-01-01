"""Verify the corrected Caribou scenes and the signed-off renderer input pins."""
import hashlib
import json
import mmap
import os
from pathlib import Path
import runpy
import unittest


SOURCE = Path(__file__).resolve().parents[1]
PROFILE = SOURCE / "image/orange-pi-4-pro"
R = runpy.run_path(str(PROFILE / "renderer-fixes/stage.py"))
FIXTURE = (SOURCE.parent / "remediation/qualification06/hardware-test-only"
           / "Caribou-OrangePi4Pro-Beta-2.2-Beta1-Verified.img")
SCENES = R["PREFIX"] + "scenes.json"


class ReviewedUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(os.environ.get("CARIBOU_SEC06_IMAGE", FIXTURE))
        if "CARIBOU_SEC06_IMAGE" not in os.environ and not path.exists():
            raise unittest.SkipTest("Set CARIBOU_SEC06_IMAGE to the stock sec06 fixture")
        verifier = runpy.run_path(str(PROFILE / "verify-beta-image.py"))
        with path.open("rb") as disk, mmap.mmap(disk.fileno(), 0, access=mmap.ACCESS_READ) as raw:
            _, system, _ = verifier["partitions"](raw)
            system.inventory()
            cls.files = {}
            for name in R["inventory"]():
                nr = system.file(name)
                if system.length(nr) > 128 * 1024**2:
                    raise ValueError("Unreasonable renderer size")
                cls.files[name] = b"".join(system.chunks(nr))
            cfg = R["PREFIX"] + "frame.json"
            cls.files[cfg] = system.content(cfg)
        cls.original = cls.files[SCENES]
        cls.before = cls.files.copy()
        reviewed = R["payload"]()
        for name in ("frameos", "BUILD.json"):
            cls.files[R["PREFIX"] + name] = reviewed[name]

    def corrected(self):
        data = self.original
        self.assertEqual(hashlib.sha256(data).hexdigest(), R["ORIGINAL_SCENES"])
        for char, count in (("\u2026", 43), ("\u00b0", 2), ("\u2014", 7), ("\u00b7", 12)):
            malformed = json.dumps(char.encode().decode("cp1252"))[1:-1].encode()
            self.assertEqual(data.count(malformed), count)
            data = data.replace(malformed, json.dumps(char)[1:-1].encode())
        self.assertEqual(hashlib.sha256(data).hexdigest(), R["SCENES"])
        return data

    def verify(self, scene):
        files = {**self.files, SCENES: scene}
        R["check"](files.__getitem__, lambda path: [files[path]], files.__contains__)

    def test_original_renderer_cannot_replace_new_decoder(self):
        files = {**self.before, SCENES: self.corrected()}
        with self.assertRaisesRegex(ValueError, "frameos"):
            R["check"](files.__getitem__, lambda path: [files[path]], files.__contains__)

    def test_current_ui_with_current_build_receipt(self):
        self.verify(self.corrected())

    def test_original_ui_and_unreviewed_edits_cannot_pass(self):
        for value in (self.original, self.corrected() + b" "):
            with self.assertRaisesRegex(ValueError, "scenes.json"):
                self.verify(value)

    def test_renderer_receipt_must_match_the_reviewed_decoder_and_scenes(self):
        body = self.files[R["PREFIX"] + "BUILD.json"]
        R["manifest"](body)
        for field in ("sceneFileSha256", "originalScenesSha256", "decoderSourcesSha256",
                      "decoderPatchSha256", "pixiePatchSha256", "frameosFix", "profile"):
            with self.subTest(field=field):
                receipt = json.loads(body)
                receipt["caribouRenderer"][field] = "0" * 64
                with self.assertRaisesRegex(ValueError, "ARM64 build receipt"):
                    R["manifest"](json.dumps(receipt).encode())


if __name__ == "__main__":
    unittest.main()
