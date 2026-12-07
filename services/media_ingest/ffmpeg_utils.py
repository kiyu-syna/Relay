from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Optional


class FFprobeNotFoundError(RuntimeError):
    pass


def _find(name: str, env_var: str) -> Optional[str]:
    env_path = os.environ.get(env_var)
    if env_path and Path(env_path).is_file():
        return str(Path(env_path).resolve())
    exe = f"{name}.exe" if sys.platform == "win32" else name
    for directory in (Path(r"C:\ffmpeg\bin"),):
        candidate = directory / exe
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    return str(Path(found).resolve()) if found and Path(found).is_file() else None


def find_ffmpeg_binary() -> Optional[str]:
    return _find("ffmpeg", "RELAY_FFMPEG_PATH")


def find_ffprobe_binary() -> Optional[str]:
    return _find("ffprobe", "RELAY_FFPROBE_PATH")


def resolve_ffprobe() -> str:
    found = find_ffprobe_binary()
    if found:
        return found
    raise FFprobeNotFoundError("Không tìm thấy ffprobe trong PATH hoặc tại C:/ffmpeg/bin/ffprobe.exe.")


def canonical_path(value: str) -> Path:
    if not isinstance(value, str) or not value or "\x00" in value or len(value) > 4096:
        raise ValueError("Invalid media path")
    # Only native absolute paths. Reject device namespaces, ADS and network paths.
    if value.startswith(("\\\\", "//")) or (os.name == "nt" and ":" in value[2:]):
        raise ValueError("Invalid media path")
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Invalid media path")
    return path.resolve()
