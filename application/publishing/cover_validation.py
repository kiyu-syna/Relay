"""Checks for the optional cover image of a video."""

from __future__ import annotations

from pathlib import Path

COVER_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
COVER_MAX_BYTES = 20 * 1024 * 1024
COVER_MAX_PIXELS = 100_000_000  # guards against decompression bombs

_SIGNATURES = {
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".webp": (b"RIFF",),
}


def validate_cover_image(value: str) -> str:
    """The resolved path of a real, readable cover image; "" for no cover. Raises ValueError otherwise."""
    text = str(value or "").strip()
    if not text:
        return ""
    path = Path(text)
    suffix = path.suffix.lower()
    if suffix not in COVER_EXTENSIONS:
        raise ValueError("Ảnh cover phải là .jpg, .png hoặc .webp.")
    if not path.is_file():
        raise ValueError("Không tìm thấy ảnh cover.")
    size = path.stat().st_size
    if size <= 0:
        raise ValueError("Ảnh cover bị rỗng.")
    if size > COVER_MAX_BYTES:
        raise ValueError("Ảnh cover quá lớn (tối đa 20 MB).")
    with path.open("rb") as handle:
        head = handle.read(16)
    if not head.startswith(_SIGNATURES[suffix]) or (suffix == ".webp" and head[8:12] != b"WEBP"):
        raise ValueError(f"File {path.name} không phải ảnh {suffix.lstrip('.').upper()} hợp lệ.")
    try:
        from PIL import Image  # optional: a deeper check when Pillow is installed
    except ImportError:
        return str(path.resolve())
    try:
        with Image.open(path) as image:
            width, height = image.size
            if width <= 0 or height <= 0 or width * height > COVER_MAX_PIXELS:
                raise ValueError("Kích thước ảnh cover không hợp lệ.")
            image.verify()
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - any decoder failure means the file is not a usable image
        raise ValueError(f"Ảnh cover {path.name} bị hỏng hoặc không đọc được.") from exc
    return str(path.resolve())
