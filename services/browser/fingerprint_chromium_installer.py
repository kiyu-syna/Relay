"""Downloads the pinned Fingerprint Chromium build once and keeps it in the app's browser runtime folder."""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

from services.browser.browser_runtime_service import default_browser_runtime_root

# adryfish/fingerprint-chromium release 150.0.7871.186, Windows x64. The hash comes from the release's own asset digest.
VERSION = "150.0.7871.186"
ARCHIVE_NAME = "ungoogled-chromium_150.0.7871.186-1.1_windows_x64.zip"
DOWNLOAD_URL = f"https://github.com/adryfish/fingerprint-chromium/releases/download/{VERSION}/{ARCHIVE_NAME}"
ARCHIVE_SHA256 = "4d549c326e51ebbabf562fd365eb5380d9d4a81200da2c60f075c688d9a77e03"
RUNTIME_ID = f"fingerprint-chromium-{VERSION}"


class FingerprintChromiumError(RuntimeError):
    pass


def _download(url: str, target: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "Relay"})
    with urllib.request.urlopen(request, timeout=60) as response, target.open("wb") as handle:
        shutil.copyfileobj(response, handle, 1024 * 1024)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _extract(archive: Path, destination: Path) -> None:
    root = destination.resolve()
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            target = (destination / member.filename).resolve()
            if root != target and root not in target.parents:
                raise FingerprintChromiumError("Gói Fingerprint Chromium chứa đường dẫn không hợp lệ.")
        bundle.extractall(destination)


def _find_executable(folder: Path) -> Path | None:
    for candidate in sorted(folder.rglob("chrome.exe"), key=lambda item: len(item.parts)):
        if candidate.is_file():
            return candidate
    return None


def installed_executable(runtime_root: str | os.PathLike | None = None) -> Path | None:
    folder = Path(runtime_root or default_browser_runtime_root()) / RUNTIME_ID
    return _find_executable(folder) if folder.is_dir() else None


def ensure_fingerprint_chromium(
    runtime_root: str | os.PathLike | None = None,
    *,
    download: Callable[[str, Path], None] = _download,
) -> Path:
    """The chrome.exe of the pinned build, downloaded and unpacked on first use."""
    existing = installed_executable(runtime_root)
    if existing is not None:
        return existing.resolve()
    root = Path(runtime_root or default_browser_runtime_root())
    final = root / RUNTIME_ID
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fpc-", dir=root) as scratch_name:
        scratch = Path(scratch_name)
        archive = scratch / ARCHIVE_NAME
        try:
            download(DOWNLOAD_URL, archive)
        except OSError as exc:
            raise FingerprintChromiumError(f"Không tải được Fingerprint Chromium: {exc}") from exc
        if _sha256(archive) != ARCHIVE_SHA256:
            raise FingerprintChromiumError("Bản Fingerprint Chromium tải về không khớp mã SHA-256, đã bỏ.")
        unpacked = scratch / "unpacked"
        _extract(archive, unpacked)
        if _find_executable(unpacked) is None:
            raise FingerprintChromiumError("Gói Fingerprint Chromium không có chrome.exe.")
        try:
            unpacked.rename(final)
        except OSError as exc:
            if installed_executable(runtime_root) is None:
                raise FingerprintChromiumError("Không lưu được bản Fingerprint Chromium trong thư mục runtime.") from exc
    installed = _find_executable(final)
    if installed is None:
        raise FingerprintChromiumError("Không tìm thấy chrome.exe sau khi giải nén.")
    return installed.resolve()
