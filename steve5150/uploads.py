from __future__ import annotations

import errno
import hashlib
import os
import secrets
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from .image_optimize import ImageOptimizationError, render_display_image


ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif"}
HEIF_BRANDS = {
    b"heic",
    b"heix",
    b"hevc",
    b"hevx",
    b"heim",
    b"heis",
    b"mif1",
    b"msf1",
    b"heif",
}


class UploadRejected(ValueError):
    pass


@dataclass(frozen=True)
class StoredUpload:
    original_filename: str
    stored_filename: str
    byte_count: int
    sha256: str
    path: Path


def _extension(name: str) -> str:
    return Path(name).suffix.lower()


def _magic_kind(header: bytes) -> str | None:
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(header) >= 12 and header[4:8] == b"ftyp":
        brands = {header[8:12]}
        for offset in range(16, min(len(header), 64), 4):
            brands.add(header[offset : offset + 4])
        if brands & HEIF_BRANDS:
            return "heif"
    return None


def _extension_matches(kind: str, ext: str) -> bool:
    if kind == "jpeg":
        return ext in {".jpg", ".jpeg"}
    if kind == "png":
        return ext == ".png"
    if kind == "heif":
        return ext in {".heic", ".heif"}
    return False


def sanitize_name(original: str) -> str:
    basename = Path(original or "").name
    cleaned = secure_filename(basename)
    if not cleaned:
        raise UploadRejected("Filename is empty after sanitization")
    ext = _extension(cleaned)
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadRejected("Unsupported file extension")
    return cleaned


def collision_safe_name(assets_dir: Path, cleaned: str) -> str:
    candidate = assets_dir / cleaned
    if not candidate.exists():
        return cleaned
    stem = Path(cleaned).stem
    ext = Path(cleaned).suffix.lower()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for _ in range(20):
        suffix = secrets.token_hex(3)
        name = f"{stem}-{stamp}-{suffix}{ext}"
        if not (assets_dir / name).exists():
            return name
    raise UploadRejected("Could not allocate a collision-safe filename")


def ensure_same_filesystem(staging_dir: Path, assets_dir: Path) -> None:
    staging_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)
    if staging_dir.stat().st_dev != assets_dir.stat().st_dev:
        raise RuntimeError("Staging and assets directories must be on the same filesystem")


def publish_upload(staging_path: Path, final_path: Path, *, byte_count: int, min_free_bytes: int) -> None:
    try:
        # Claim the name atomically. The caller removes staging_path in its finally block.
        os.link(staging_path, final_path, follow_symlinks=False)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise

    # systemd ReadWritePaths creates separate bind mounts even on the same disk.
    # Copy validated bytes to a hidden, non-image file on the destination mount,
    # then link it there without replacement so FrameOS only sees the complete published image.
    if shutil.disk_usage(final_path.parent).free < min_free_bytes + byte_count:
        raise UploadRejected("Not enough free space to safely publish the upload")
    temporary = final_path.parent / f".steve5150-upload-{secrets.token_urlsafe(16)}.part"
    created = False
    try:
        with temporary.open("xb") as target:
            created = True
            os.chmod(temporary, 0o600)
            with staging_path.open("rb") as source:
                shutil.copyfileobj(source, target, length=256 * 1024)
            target.flush()
            os.fsync(target.fileno())
        os.link(temporary, final_path, follow_symlinks=False)
    finally:
        if created:
            temporary.unlink(missing_ok=True)


def store_upload(
    file: FileStorage,
    *,
    assets_dir: Path,
    staging_dir: Path,
    max_file_bytes: int,
    min_free_bytes: int,
) -> StoredUpload:
    original = file.filename or ""
    cleaned = sanitize_name(original)
    ensure_same_filesystem(staging_dir, assets_dir)

    free = shutil.disk_usage(assets_dir).free
    if free < min_free_bytes + max_file_bytes:
        raise UploadRejected("Not enough free space to safely accept the upload")

    source_ext = _extension(cleaned)
    staging_name = f".upload-{secrets.token_urlsafe(16)}{source_ext}"
    staging_path = staging_dir / staging_name
    digest = hashlib.sha256()
    total = 0
    first = b""

    try:
        with staging_path.open("xb") as handle:
            while True:
                chunk = file.stream.read(256 * 1024)
                if not chunk:
                    break
                if not first:
                    first = chunk[:64]
                total += len(chunk)
                if total > max_file_bytes:
                    raise UploadRejected("File exceeds the per-file size limit")
                digest.update(chunk)
                handle.write(chunk)
            handle.flush()
            os.fsync(handle.fileno())

        if total == 0:
            raise UploadRejected("Empty files are not accepted")

        kind = _magic_kind(first)
        ext = _extension(cleaned)
        if kind is None or not _extension_matches(kind, ext):
            raise UploadRejected("File content does not match an accepted image type")

        display_name = Path(cleaned).stem + ".jpg"
        optimized_path = staging_dir / f".optimized-{secrets.token_urlsafe(16)}.jpg"
        try:
            try:
                optimized = render_display_image(
                    staging_path,
                    optimized_path,
                    kind=kind,
                    min_free_bytes=min_free_bytes,
                )
            except ImageOptimizationError as exc:
                raise UploadRejected(str(exc)) from exc

            # Two requests may finish rendering the same display name together.
            # A collision must never replace the first completed image.
            for _ in range(20):
                stored_name = collision_safe_name(assets_dir, display_name)
                final_path = assets_dir / stored_name
                try:
                    publish_upload(
                        optimized_path,
                        final_path,
                        byte_count=optimized.byte_count,
                        min_free_bytes=min_free_bytes,
                    )
                except FileExistsError:
                    continue
                except OSError as exc:
                    if exc.errno in (errno.EPERM, errno.EOPNOTSUPP, errno.EMLINK):
                        raise UploadRejected("Storage cannot safely publish the upload") from exc
                    raise
                break
            else:
                raise UploadRejected("Could not safely claim a photo filename")
        finally:
            optimized_path.unlink(missing_ok=True)

        return StoredUpload(
            original_filename=original,
            stored_filename=stored_name,
            byte_count=optimized.byte_count,
            sha256=optimized.sha256,
            path=final_path,
        )
    finally:
        try:
            staging_path.unlink(missing_ok=True)
        except OSError:
            pass
