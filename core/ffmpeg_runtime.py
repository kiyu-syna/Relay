from __future__ import annotations

import os
import sys
from pathlib import Path

from core.playwright_runtime import _node_compatible_windows_path


def configure_packaged_ffmpeg(executable: str | None = None) -> Path | None:
    """Put the FFmpeg shipped with Relay first on PATH, so a computer without FFmpeg can publish.

    The installer lays it out beside the backend: <resources>/backend and <resources>/ffmpeg.
    """
    if executable is None and not getattr(sys, "frozen", False):
        return None
    folder = _node_compatible_windows_path(Path(executable or sys.executable).resolve().parent.parent / "ffmpeg")
    if not (folder / "ffprobe.exe").is_file():
        return None
    os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")
    return folder
