"""Images embedded in blog posts.

Uploaded from the post editor, stored on the data volume beside the posts, and
served from /blog-media/ (login needed when only restricted posts use the image;
see BlogMedia in app/routes/blog.py). Every upload is re-encoded, which strips
EXIF metadata (including GPS position) and anything hidden in the file.
"""
from __future__ import annotations

import io
import secrets
from pathlib import Path

from PIL import Image, ImageOps

IMAGES_DIR = Path(__file__).resolve().parents[2] / "data" / "blog-images"
URL_PREFIX = "/blog-media"

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_SOURCE_DIMENSION = 10_000   # reject before decoding anything larger
MAX_DISPLAY_DIMENSION = 1600    # longest side after resizing; the post column is ~65ch

# Pillow format -> (file extension, save options)
_FORMATS = {
    "JPEG": (".jpg", {"quality": 85, "optimize": True}),
    "PNG": (".png", {"optimize": True}),
    "WEBP": (".webp", {"quality": 85}),
}


def save_image(file_bytes: bytes) -> str:
    """Validate, shrink and store an uploaded image. Returns its URL."""
    if not file_bytes:
        raise ValueError("No image was sent.")
    if len(file_bytes) > MAX_FILE_BYTES:
        raise ValueError(f"Image exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MB limit.")

    try:
        with Image.open(io.BytesIO(file_bytes)) as img:
            fmt = img.format
            if fmt not in _FORMATS:
                raise ValueError("Use a JPEG, PNG or WebP image.")
            if max(img.size) > MAX_SOURCE_DIMENSION:
                raise ValueError(f"Image dimensions must not exceed {MAX_SOURCE_DIMENSION} px per side.")
            img = ImageOps.exif_transpose(img)
            img.thumbnail((MAX_DISPLAY_DIMENSION, MAX_DISPLAY_DIMENSION), Image.LANCZOS)
            if fmt == "JPEG" and img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            ext, options = _FORMATS[fmt]
            buf = io.BytesIO()
            img.save(buf, format=fmt, **options)
    except ValueError:
        raise
    except Exception:
        raise ValueError("File is not a valid image.")

    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(8)}{ext}"
    (IMAGES_DIR / name).write_bytes(buf.getvalue())
    return f"{URL_PREFIX}/{name}"
