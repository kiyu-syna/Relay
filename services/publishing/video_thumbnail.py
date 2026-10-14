"""Cover image for a downloaded video, cut from the file with FFmpeg and cached on disk."""

from __future__ import annotations

import hashlib
import subprocess
import sys
import threading
from pathlib import Path

from core.utils import logger
from services.publishing.youtube_shorts_converter import (
    YouTubeShortsConversionError,
    _resolve_ffmpeg,
)

_LOCK = threading.Lock()
THUMBNAIL_HEIGHT = 320
# A little into the clip: the very first frame is often black or a transition.
SEEK_SECONDS = ("1", "0")


def _cache_name(video_path: Path) -> str:
    stat = video_path.stat()
    digest = hashlib.sha1(f"{video_path}|{stat.st_size}|{int(stat.st_mtime)}".encode("utf-8"))
    return f"{digest.hexdigest()[:24]}.jpg"


def thumbnail_for(video_path: str | Path, cache_dir: str | Path, *, timeout_seconds: float = 25) -> Path | None:
    """Path of the cached cover image, creating it first if needed; None when it cannot be made."""
    source = Path(video_path)
    if not source.is_file():
        return None
    target_dir = Path(cache_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / _cache_name(source)
    if target.is_file() and target.stat().st_size > 0:
        return target
    try:
        ffmpeg = _resolve_ffmpeg()
    except YouTubeShortsConversionError as exc:
        logger.warning("Không tạo được ảnh bìa video: %s", exc)
        return None
    creation_flags = 0x08000000 if sys.platform == "win32" else 0  # no console window
    with _LOCK:
        if target.is_file() and target.stat().st_size > 0:
            return target
        for seek in SEEK_SECONDS:
            command = [
                ffmpeg, "-y", "-v", "error", "-ss", seek, "-i", str(source),
                "-frames:v", "1", "-vf", f"scale=-2:{THUMBNAIL_HEIGHT}", "-q:v", "4", str(target),
            ]
            try:
                subprocess.run(
                    command, capture_output=True, timeout=timeout_seconds, check=True,
                    creationflags=creation_flags,
                )
            except (subprocess.SubprocessError, OSError) as exc:
                logger.debug("FFmpeg chưa cắt được ảnh bìa tại %ss: %s", seek, exc)
                continue
            if target.is_file() and target.stat().st_size > 0:
                return target
    try:
        target.unlink(missing_ok=True)
    except OSError:
        pass
    return None
