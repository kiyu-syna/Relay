"""Videos dragged onto the publish list.

A page cannot learn the path of a file dropped on it, so the file's bytes are sent to the app and kept here.
"""
from __future__ import annotations

import asyncio
import os
import re
import uuid
from pathlib import Path
from typing import AsyncIterable

DROPPED_SUFFIXES = {".mp4", ".m4v", ".mov", ".webm"}
MAX_DROPPED_BYTES = 16 * 1024**3
MAX_NAME_CHARS = 180


class DroppedUploadError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def clean_name(value: str) -> str:
    """The file's own name without any folder, or an error for one that cannot be kept."""
    name = value.replace("\\", "/").rsplit("/", 1)[-1].strip()[:MAX_NAME_CHARS]
    if not name or name in {".", ".."} or any(ord(char) < 32 for char in name):
        raise DroppedUploadError(400, "Tên file không hợp lệ.")
    if Path(name).suffix.lower() not in DROPPED_SUFFIXES:
        raise DroppedUploadError(415, "Chỉ nhận video mp4, m4v, mov hoặc webm.")
    return name


def _free_name(directory: Path, name: str) -> str:
    path = Path(name)
    stem = re.sub(r'[<>:"/\\|?*]+', "_", path.stem).strip(" .")[:120] or "video"
    candidate = f"{stem}{path.suffix.lower()}"
    if not (directory / candidate).exists():
        return candidate
    return f"{stem}-{uuid.uuid4().hex[:8]}{path.suffix.lower()}"


async def store_dropped_video(
    chunks: AsyncIterable[bytes],
    name: str,
    directory: Path,
    max_bytes: int | None = None,
) -> dict:
    """Writes the incoming bytes to `directory`. A file that did not arrive whole is never left behind."""
    limit = MAX_DROPPED_BYTES if max_bytes is None else max_bytes
    name = clean_name(name)
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / _free_name(directory, name)
    partial = directory / f".{uuid.uuid4().hex}.part"
    total = 0
    try:
        with partial.open("wb") as handle:
            async for chunk in chunks:
                total += len(chunk)
                if total > limit:
                    raise DroppedUploadError(413, "Video quá lớn.")
                await asyncio.to_thread(handle.write, chunk)
        if total == 0:
            raise DroppedUploadError(400, "File rỗng.")
        os.replace(partial, final)
    except BaseException:
        # Also when the page goes away half way: the request is cancelled, not failed.
        partial.unlink(missing_ok=True)
        raise
    return {"path": str(final), "name": final.name, "bytes": total}
