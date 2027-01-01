from __future__ import annotations

import hashlib
import os
import secrets
import subprocess
import tempfile
import signal
import time
import threading
from contextlib import contextmanager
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


def _open_source(source: Path, *, kind: str, work_dir: Path, preview: bool = False, reserve: int = 0) -> Image.Image:
    if kind != "heif":
        try:
            return Image.open(source, formats=("JPEG", "PNG"))
        except (UnidentifiedImageError, OSError) as exc:
            raise ImageOptimizationError("Image could not be decoded") from exc

    if not HEIF_CONVERTER.is_file() or not os.access(HEIF_CONVERTER, os.X_OK):
        raise ImageOptimizationError("HEIC converter is unavailable")

    try:
        return _convert(source, work_dir, preview, reserve)
    except (OSError, UnidentifiedImageError, subprocess.SubprocessError) as exc:
        raise ImageOptimizationError("HEIC conversion failed") from exc


def _validate_header(header: bytes):
    size = int.from_bytes(header[:4], "big")
    if header[4:8] != b"ftyp" or not 16 <= size <= len(header) or size % 4:
        raise ImageOptimizationError("Invalid HEIF type box")
    brands = {header[:size][8:12]}
    brands.update(header[pos:pos + 4] for pos in range(16, size, 4))
    if brands.intersection((b"avif", b"avis")) or not brands.intersection(
        (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"heif", b"mif1", b"msf1")
    ):
        raise ImageOptimizationError("Unsupported HEIF format")


_HEIF_INPUT = 50 * 1024 * 1024
_HEIF_PREVIEW_PIXELS = 20_000_000
_HEIF_CLOCK = {True: 8, False: 90}
_HEIF_BASE = "/srv/frameos/tools/heif-modern-v1/"
_HEIF_PROBE = r'''"""Metadata-only helper. Run under isolated Python with prlimit, never in the app worker."""
import ctypes as c
import fcntl
import os
import sys


class Error(c.Structure):
    _fields_ = [("code", c.c_int), ("subcode", c.c_int), ("message", c.c_void_p)]


base = "/srv/frameos/tools/heif-modern-v1/"
with open(base + "bin/heif-dec", "rb") as guard:
    # Cooperate with the launcher's existing lock without parsing inside the server.
    fcntl.flock(guard, fcntl.LOCK_EX)
    lib = c.CDLL(base + "lib/libheif.so.1")

    def bind(name, result, *types):
        fn = getattr(lib, "heif_" + name)
        fn.restype = result
        fn.argtypes = list(types)
        return fn

    Ptr, ID, Num = c.c_void_p, c.c_uint32, c.c_int
    ctx = bind("context_alloc", Ptr)()
    if not ctx:
        sys.exit(1)
    load = bind("context_read_from_file", Error, Ptr, c.c_char_p, Ptr)
    if load(ctx, os.fsencode(sys.argv[1]), None).code:
        sys.exit(1)
    count = bind("context_get_number_of_top_level_images", Num, Ptr)(ctx)
    if not 1 <= count <= 8:
        sys.exit(1)
    ids = (ID * count)()
    if bind("context_get_list_of_top_level_image_IDs", Num, Ptr, c.POINTER(ID), Num)(ctx, ids, count) != count:
        sys.exit(1)
    handle_for = bind("context_get_image_handle", Error, Ptr, ID, c.POINTER(Ptr))
    total = 0
    for number in ids:
        handle = Ptr()
        if handle_for(ctx, number, c.byref(handle)).code or not handle:
            sys.exit(1)
        width = bind("image_handle_get_width", Num, Ptr)(handle)
        height = bind("image_handle_get_height", Num, Ptr)(handle)
        bind("image_handle_release", None, Ptr)(handle)
        if width < 1 or height < 1:
            sys.exit(1)
        total += width * height
        if total > int(sys.argv[2]):
            sys.exit(1)
    bind("context_free", None, Ptr)(ctx)
    space = os.statvfs(os.path.dirname(sys.argv[1]))
    # Estimate 16-bit RGBA and overhead across all images, even when we use only one.
    if space.f_bavail * space.f_frsize < int(sys.argv[3]) + total * 8 + (count + 32) * 1024 * 1024:
        sys.exit(1)
'''


def _worker(cmd, deadline, env):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ImageOptimizationError("HEIF deadline elapsed")
    with subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env) as child:
        try:
            result = child.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
        if result:
            raise ImageOptimizationError("HEIF conversion failed")


def _convert(source: Path, work: Path, preview: bool, reserve: int):
    deadline = time.monotonic() + _HEIF_CLOCK[preview]
    # Bound bytes before parsing. Both child processes see the same private copy.
    frozen = work / "input.heic"
    with source.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        if not 16 <= size <= _HEIF_INPUT:
            raise ImageOptimizationError("HEIF input size outside limits")
        space = os.statvfs(work)
        if space.f_bavail * space.f_frsize < max(0, reserve) + size + 32 * 1024 * 1024:
            raise ImageOptimizationError("Insufficient HEIF scratch space")
        with frozen.open("xb") as out:
            for _ in range(0, size, 262144):
                out.write(stream.read(min(262144, size - out.tell())))
            if out.tell() != size or stream.read(1):
                raise ImageOptimizationError("HEIF changed during copy")
    os.chmod(frozen, 0o400)
    with frozen.open("rb") as copy:
        _validate_header(copy.read(4096))
    env = {"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": _HEIF_BASE + "lib",
           "LIBHEIF_PLUGIN_PATH": _HEIF_BASE + "plugins"}
    pixels = _HEIF_PREVIEW_PIXELS if preview else MAX_IMAGE_PIXELS
    # Metadata is untrusted too. Enforce limits before the dynamic library is loaded.
    _worker(["/usr/bin/prlimit", "--cpu=4:4", "--core=0:0", "--as=536870912:536870912",
             "--fsize=0:0", "--", "/usr/bin/python3", "-I", "-B", "-S", "-c", _HEIF_PROBE,
             str(frozen), str(pixels), str(max(0, reserve))], deadline, env)
    _worker([str(HEIF_CONVERTER), str(frozen), str(work / "heif-source.png")],
            deadline, {"PATH": "/usr/bin:/bin"})
    outputs = sorted(work.glob("heif-source*.png"))
    if not 1 <= len(outputs) <= 8:
        raise ImageOptimizationError("Unexpected HEIF output count")
    total = 0
    for result in outputs:
        with Image.open(result, formats=("PNG",)) as check:
            total += check.width * check.height
            if total > pixels:
                raise ImageOptimizationError("Converted image outside limits")
    return Image.open(outputs[0], formats=("PNG",))


_preview_slot = threading.BoundedSemaphore(1)


@contextmanager
def open_preview(path: Path):
    """Keep the common path disk-free. A raw preview never queues behind another preview."""
    suffix = path.suffix.lower()
    if suffix in (".jpg", ".jpeg", ".png"):
        with Image.open(path, formats=("JPEG", "PNG")) as pic:
            yield pic
        return
    if suffix not in (".heic", ".heif"):
        raise ImageOptimizationError("Unsupported preview")
    if not _preview_slot.acquire(blocking=False):
        raise ImageOptimizationError("Preview busy")
    try:
        with tempfile.TemporaryDirectory(prefix="caribou-preview-") as work:
            with _open_source(path, kind="heif", work_dir=Path(work), preview=True) as pic:
                yield pic
    finally:
        _preview_slot.release()

# One Gunicorn worker serves two threads. Keep their HEIF scratch files from overlapping.
_upload_slot = threading.Lock()


def render_display_image(source: Path, destination: Path, *, kind: str, min_free_bytes: int = 0) -> OptimizedImage:
    if kind != "heif":
        return _render(source, destination, kind, 0)
    if not _upload_slot.acquire(timeout=8):
        raise ImageOptimizationError("Another HEIF conversion is still running. Try again.")
    try:
        return _render(source, destination, kind, min_free_bytes)
    finally:
        _upload_slot.release()


def _render(source: Path, destination: Path, kind: str, reserve: int) -> OptimizedImage:
    destination.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".steve-image-", dir=destination.parent) as temporary:
        work = Path(temporary)
        image = _open_source(source, kind=kind, work_dir=work, reserve=reserve)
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
