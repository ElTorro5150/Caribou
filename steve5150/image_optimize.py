from __future__ import annotations

import hashlib
import os
import secrets
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

DISPLAY_SIZE = (1024, 600)
JPEG_QUALITY = 90
HEIF_CONVERTER = Path("/srv/frameos/tools/heif-convert")
MAX_IMAGE_PIXELS = 100_000_000

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


class ImageOptimizationError(ValueError):
    pass


@dataclass(frozen=True)
class OptimizedImage:
    path: Path
    byte_count: int
    sha256: str
    width: int
    height: int


def _open_source(source: Path, *, kind: str, work_dir: Path) -> Image.Image:
    if kind != "heif":
        try:
            return Image.open(source)
        except (UnidentifiedImageError, OSError) as exc:
            raise ImageOptimizationError("Image could not be decoded") from exc

    if not HEIF_CONVERTER.is_file() or not os.access(HEIF_CONVERTER, os.X_OK):
        raise ImageOptimizationError("HEIC converter is unavailable")

    converted = work_dir / "heif-source.png"
    try:
        subprocess.run(
            [str(HEIF_CONVERTER), str(source), str(converted)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=90,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ImageOptimizationError("HEIC conversion failed") from exc

    candidates = sorted(work_dir.glob("heif-source*.png"))
    if not candidates:
        raise ImageOptimizationError("HEIC conversion produced no image")
    try:
        return Image.open(candidates[0])
    except (UnidentifiedImageError, OSError) as exc:
        raise ImageOptimizationError("Converted HEIC image could not be decoded") from exc


def render_display_image(source: Path, destination: Path, *, kind: str) -> OptimizedImage:
    destination.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".steve-image-", dir=destination.parent) as temporary:
        work = Path(temporary)
        image = _open_source(source, kind=kind, work_dir=work)
        try:
            if kind == "jpeg":
                try:
                    image.draft("RGB", DISPLAY_SIZE)
                except (OSError, ValueError):
                    pass

            image = ImageOps.exif_transpose(image)
            image.load()
            if image.mode != "RGB":
                if "A" in image.getbands():
                    alpha = image.getchannel("A")
                    background = Image.new("RGB", image.size, "black")
                    foreground = image.convert("RGB")
                    background.paste(foreground, mask=alpha)
                    image = background
                else:
                    image = image.convert("RGB")

            image.thumbnail(DISPLAY_SIZE, Image.Resampling.LANCZOS)

            canvas = Image.new("RGB", DISPLAY_SIZE, "black")
            x = (DISPLAY_SIZE[0] - image.width) // 2
            y = (DISPLAY_SIZE[1] - image.height) // 2
            canvas.paste(image, (x, y))

            staged = work / "display.jpg"
            canvas.save(
                staged,
                format="JPEG",
                quality=JPEG_QUALITY,
                subsampling=2,
                optimize=False,
                progressive=False,
            )
        finally:
            try:
                image.close()
            except Exception:
                pass

        data = staged.read_bytes()
        digest = hashlib.sha256(data).hexdigest()

        pending = destination.parent / f".steve-display-{secrets.token_urlsafe(12)}.part"
        try:
            with pending.open("xb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(pending, 0o600)
            os.replace(pending, destination)
        finally:
            pending.unlink(missing_ok=True)

    return OptimizedImage(
        path=destination,
        byte_count=len(data),
        sha256=digest,
        width=DISPLAY_SIZE[0],
        height=DISPLAY_SIZE[1],
    )
