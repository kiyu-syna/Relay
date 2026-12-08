"""Downloads DynaCut's installer and opens it. The person goes through the installer themselves."""
from __future__ import annotations

import os
import re
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

import requests

from core.utils import logger

# DynaCut's own download link; it points at the newest release.
DOWNLOAD_URL = "https://dynacut-worker-serverless-1987.dynacut.workers.dev/download?source=app"
# The first DynaCut that Relay can hand videos to.
MINIMUM_VERSION = (0, 8, 6)
INSTALLER_NAME = re.compile(r"DynaCut-AI-Setup-(\d+)\.(\d+)\.(\d+)-x64\.exe")


class DynaCutInstaller:
    def __init__(self, folder: Path | None = None, get=requests.get, launch=None):
        self.folder = folder or Path(tempfile.gettempdir()) / "relay-dynacut"
        self._get = get
        self._launch = launch or (lambda path: os.startfile(path))  # noqa: S606 - the installer just downloaded
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._state = {"phase": "idle", "received": 0, "total": 0, "error": ""}

    def status(self) -> dict:
        with self._lock:
            return dict(self._state)

    def _set(self, **changes) -> None:
        with self._lock:
            self._state.update(changes)

    def start(self) -> dict:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return dict(self._state)
            self._state = {"phase": "downloading", "received": 0, "total": 0, "error": ""}
            self._thread = threading.Thread(target=self._run, daemon=True, name="dynacut-installer")
            self._thread.start()
            return dict(self._state)

    def wait(self) -> None:
        if self._thread:
            self._thread.join()

    def _run(self) -> None:
        try:
            self._launch(self._download())
            self._set(phase="installing")
        except Exception as exc:
            logger.warning("[DynaCut] Không cài được: %s", exc)
            message = str(exc) if isinstance(exc, ValueError) else "Không tải được bộ cài. Hãy kiểm tra mạng rồi thử lại."
            self._set(phase="failed", error=message)

    def _download(self) -> Path:
        with self._get(DOWNLOAD_URL, stream=True, timeout=30) as response:
            response.raise_for_status()
            name = urlsplit(response.url).path.rsplit("/", 1)[-1]
            found = INSTALLER_NAME.fullmatch(name)
            if not response.url.startswith("https://") or not found:
                raise ValueError("Đường dẫn tải DynaCut không hợp lệ.")
            if tuple(map(int, found.groups())) < MINIMUM_VERSION:
                raise ValueError("Bản DynaCut dùng được với Relay chưa phát hành. Hãy thử lại sau.")
            total = int(response.headers.get("Content-Length") or 0)
            target = self.folder / name
            if total and target.is_file() and target.stat().st_size == total:
                return target
            self.folder.mkdir(parents=True, exist_ok=True)
            partial = target.with_suffix(".part")
            received = 0
            with partial.open("wb") as handle:
                for chunk in response.iter_content(1024 * 1024):
                    handle.write(chunk)
                    received += len(chunk)
                    self._set(received=received, total=total)
        with partial.open("rb") as handle:
            is_program = handle.read(2) == b"MZ"
        if not is_program or (total and received != total):
            partial.unlink(missing_ok=True)
            raise ValueError("Bộ cài tải về bị thiếu hoặc hỏng. Hãy thử lại.")
        os.replace(partial, target)
        return target


installer = DynaCutInstaller()
