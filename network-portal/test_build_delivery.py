from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path

import build_delivery as builder


class PortalDeliveryBuilderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = Path(__file__).resolve().parents[1]
        cls.source = "a" * 40

    def test_collect_has_exact_public_inventory_and_renderer_manifest(self):
        files = builder.collect(self.repo, self.source)
        self.assertEqual(len(files), 33)
        self.assertEqual(
            files["configuration/connectivity.conf"],
            builder.CONNECTIVITY,
        )
        self.assertEqual(
            set(name.removeprefix("code/") for name in files if name.startswith("code/") and name.endswith(".py")),
            set(builder.PORTAL_MODULES + builder.PILOT_MODULES + builder.RECOVERY_MODULES),
        )
        renderer = json.loads(files["code/renderer-files.json"])
        self.assertEqual(renderer["schema"], 1)
        self.assertEqual(renderer["source"], self.source)
        self.assertEqual(set(renderer["files"]), set(builder.RENDERER_SUBSET))
        for name in builder.RENDERER_SUBSET:
            self.assertEqual(
                renderer["files"][name],
                builder.digest(files[f"code/{name}"]),
            )

    def test_payload_is_deterministic_and_exact(self):
        files = builder.collect(self.repo, self.source)
        first = builder.build_payload(files, self.source)
        second = builder.build_payload(files, self.source)
        self.assertEqual(first, second)

        with zipfile.ZipFile(BytesIO(first)) as archive:
            self.assertEqual(
                set(archive.namelist()),
                set(files) | {"manifest.json"},
            )
            manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual(manifest["schema"], 1)
        self.assertEqual(manifest["source"], self.source)
        self.assertEqual(
            manifest["files"],
            {name: builder.digest(value) for name, value in sorted(files.items())},
        )

    def test_installer_is_pinned_to_source_and_payload(self):
        template = (self.repo / "network-portal" / "install_portal.py").read_bytes()
        payload_sha = "b" * 64
        installed = builder.pin_installer(template, self.source, payload_sha)
        text = installed.decode()
        self.assertIn(f"PAYLOAD_SHA256='{payload_sha}'", text)
        self.assertIn(f"SOURCE='{self.source}'", text)
        self.assertNotIn(builder.PAYLOAD_SHA_LINE, text)
        self.assertNotIn(builder.SOURCE_LINE, text)

    def test_build_refuses_existing_output_and_writes_private_delivery(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            output = root / "delivery"
            result = builder.build(self.repo, output, self.source)
            self.assertEqual(result["schema"], 1)
            self.assertEqual(result["source"], self.source)
            self.assertEqual(result["fileCount"], 33)
            self.assertEqual(
                result["payloadSha256"],
                builder.digest((output / "payload.zip").read_bytes()),
            )
            self.assertEqual(
                result["installerSha256"],
                builder.digest((output / "installer.py").read_bytes()),
            )
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE((output / "payload.zip").stat().st_mode), 0o600)
                self.assertEqual(stat.S_IMODE((output / "installer.py").stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE((output / "BUILD.json").stat().st_mode), 0o600)
            with self.assertRaisesRegex(ValueError, "fresh-output-directory"):
                builder.build(self.repo, output, self.source)

    def test_bad_source_and_changed_template_markers_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "exact-source"):
            builder.collect(self.repo, "not-a-commit")
        with self.assertRaisesRegex(ValueError, "template-pin-markers"):
            builder.pin_installer(b"PAYLOAD_SHA256=''\n", self.source, "c" * 64)


if __name__ == "__main__":
    unittest.main()
