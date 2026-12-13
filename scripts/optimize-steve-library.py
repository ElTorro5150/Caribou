#!/usr/bin/env python3
"""Preprocess Steve's current photo library to native 1024x600 display files.

Default mode is read-only with respect to /srv/assets: every source is decoded
and rendered into a disposable workspace, then validated and reported.

--apply first copies every original into a timestamped backup on /mnt/frameos,
then publishes the validated display copies atomically and removes superseded
source names only after their replacements exist.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from PIL import Image

from steve5150.image_optimize import DISPLAY_SIZE, render_display_image

ASSETS = Path("/srv/assets")
BACKUP_ROOT = Path("/mnt/frameos/backups")
SUPPORTED = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".heic": "heif", ".heif": "heif"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_files() -> list[Path]:
    return sorted(
        p for p in ASSETS.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED and not p.name.startswith(".")
    )


def output_names(sources: list[Path]) -> dict[Path, str]:
    used: set[str] = set()
    result: dict[Path, str] = {}
    for source in sources:
        base = source.stem + ".jpg"
        candidate = base
        if candidate.lower() in used:
            candidate = f"{source.stem}-{sha256(source)[:8]}.jpg"
        if candidate.lower() in used:
            raise RuntimeError(f"Could not create unique output name for {source.name}")
        used.add(candidate.lower())
        result[source] = candidate
    return result


def validate_display(path: Path) -> None:
    with Image.open(path) as image:
        if image.size != DISPLAY_SIZE:
            raise RuntimeError(f"{path.name}: expected {DISPLAY_SIZE}, got {image.size}")
        if image.format != "JPEG":
            raise RuntimeError(f"{path.name}: expected JPEG, got {image.format}")
        image.verify()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    sources = source_files()
    if not sources:
        raise SystemExit("No supported photos found")

    names = output_names(sources)
    source_snapshot = {
        p.name: {"bytes": p.stat().st_size, "sha256": sha256(p)}
        for p in sources
    }

    with tempfile.TemporaryDirectory(prefix="steve-native-", dir="/mnt/frameos/experiments") as td:
        workspace = Path(td)
        rendered: dict[Path, Path] = {}
        rows = []
        for source in sources:
            destination = workspace / names[source]
            result = render_display_image(
                source,
                destination,
                kind=SUPPORTED[source.suffix.lower()],
            )
            validate_display(destination)
            rendered[source] = destination
            rows.append({
                "source": source.name,
                "sourceBytes": source.stat().st_size,
                "output": destination.name,
                "outputBytes": result.byte_count,
                "outputSha256": result.sha256,
            })

        original_bytes = sum(row["sourceBytes"] for row in rows)
        optimized_bytes = sum(row["outputBytes"] for row in rows)
        print(json.dumps({
            "count": len(rows),
            "display": {"width": DISPLAY_SIZE[0], "height": DISPLAY_SIZE[1]},
            "originalBytes": original_bytes,
            "optimizedBytes": optimized_bytes,
            "savedBytes": original_bytes - optimized_bytes,
            "reductionPercent": round((1 - optimized_bytes / original_bytes) * 100, 1),
            "files": rows,
        }, indent=2))

        if not args.apply:
            print("PASS: all current photos rendered and validated in a disposable workspace; /srv/assets unchanged.")
            return

        stamp = time.strftime("%Y%m%dT%H%M%S")
        backup = BACKUP_ROOT / f"steve-assets-pre-native-{stamp}"
        backup.mkdir(parents=True, exist_ok=False)
        for source in sources:
            shutil.copy2(source, backup / source.name)

        backup_snapshot = {
            p.name: {"bytes": p.stat().st_size, "sha256": sha256(p)}
            for p in sorted(backup.iterdir()) if p.is_file()
        }
        if backup_snapshot != source_snapshot:
            raise RuntimeError("Backup verification failed; production assets were not modified")

        final_names = set(names.values())
        source_names = {p.name for p in sources}
        for final_name in final_names:
            final = ASSETS / final_name
            if final.exists() and final.name not in source_names:
                raise RuntimeError(f"Refusing to overwrite unrelated asset: {final.name}")

        installed = []
        for source in sources:
            prepared = rendered[source]
            final = ASSETS / names[source]
            pending = ASSETS / f".steve-native-{source.stem}-{os.getpid()}.part"
            try:
                shutil.copyfile(prepared, pending)
                with pending.open("rb") as handle:
                    os.fsync(handle.fileno())
                os.replace(pending, final)
            finally:
                pending.unlink(missing_ok=True)
            validate_display(final)
            if final != source:
                source.unlink()
            installed.append(final)

        current = source_files()
        if len(current) != len(sources):
            raise RuntimeError(f"Expected {len(sources)} display files after conversion, got {len(current)}")
        for path in current:
            validate_display(path)

        manifest = {
            "backup": str(backup),
            "source": source_snapshot,
            "installed": {
                p.name: {"bytes": p.stat().st_size, "sha256": sha256(p)}
                for p in current
            },
        }
        (backup / "MIGRATION.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"backup={backup}")
        print(f"installed_count={len(current)}")
        print(f"installed_bytes={sum(p.stat().st_size for p in current)}")
        print("PASS: production photo library is now native 1024x600 with verified backup retained.")


if __name__ == "__main__":
    main()
