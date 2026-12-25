from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path
from tempfile import NamedTemporaryFile


_LOGGER = logging.getLogger(__name__)
_DRIVER_PATCH_LOCK = threading.Lock()
_CHECKED_DRIVER_BUNDLES: set[Path] = set()
_SHARED_WORKER_PATCH_MARKER = "DynaTool: detach unsupported shared workers before context validation."
_SHARED_WORKER_ASSERTION = """        const session2 = this._session.createChildSession(sessionId);
        assert(targetInfo.browserContextId, "targetInfo: " + JSON.stringify(targetInfo, null, 2));"""
_SHARED_WORKER_GUARD = f"""        const session2 = this._session.createChildSession(sessionId);
        // {_SHARED_WORKER_PATCH_MARKER}
        if (targetInfo.type === "shared_worker") {{
          session2.detach().catch(() => {{
          }});
          return;
        }}
        assert(targetInfo.browserContextId, "targetInfo: " + JSON.stringify(targetInfo, null, 2));"""


def patch_driver_bundle(bundle_path: Path) -> bool:
    """Apply compatibility fixes to the pinned Patchright driver."""
    source = bundle_path.read_text(encoding="utf-8")
    # Array.at accepts -length as its first index. This matters for .last on a single match.
    patched = source.replace("partNth < -(currentScopingElements.length - 1)", "partNth < -currentScopingElements.length")
    if _SHARED_WORKER_PATCH_MARKER not in source:
        patched = patched.replace(_SHARED_WORKER_ASSERTION, _SHARED_WORKER_GUARD, 1)
    if patched == source:
        return False

    temporary_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=bundle_path.parent, delete=False) as output:
            temporary_path = Path(output.name)
            output.write(patched)
        os.replace(temporary_path, bundle_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return True


def _prepare_patchright_driver() -> None:
    from patchright._impl import _driver

    _, cli = _driver.compute_driver_executable()
    bundle_path = Path(cli).parent / "lib" / "coreBundle.js"
    with _DRIVER_PATCH_LOCK:
        if bundle_path not in _CHECKED_DRIVER_BUNDLES:
            try:
                patch_driver_bundle(bundle_path)
            except OSError as exc:
                _LOGGER.warning("Không thể cập nhật bản vá tương thích Patchright: %s", exc)
            else:
                _CHECKED_DRIVER_BUNDLES.add(bundle_path)


def sync_playwright():
    from patchright.sync_api import sync_playwright as create_manager

    _prepare_patchright_driver()
    return create_manager()


def async_playwright():
    from patchright.async_api import async_playwright as create_manager

    _prepare_patchright_driver()
    return create_manager()


def _node_compatible_windows_path(path: Path) -> Path:
    """Remove Windows verbatim prefixes that Node cannot use for CLI scripts."""
    value = str(path)
    if os.name != "nt":
        return path
    if value.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + value[8:])
    if value.startswith("\\\\?\\"):
        return Path(value[4:])
    return path


def configure_packaged_patchright_driver() -> tuple[Path, Path] | None:
    """Point Patchright at the driver shipped beside the packaged backend."""
    configured = str(os.environ.get("DYNA_PATCHRIGHT_DRIVER_DIR") or "").strip()
    if getattr(sys, "frozen", False):
        # Use the writable user cache. Patchright otherwise defaults to its
        # own package directory in a frozen app.
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "")
    if not configured:
        return None

    # Tauri's resource_dir uses a Windows verbatim path (``\\?\C:\...``).
    # CreateProcess accepts that form for node.exe, but Node interprets the
    # accompanying CLI script as ``C:`` and exits before Patchright can finish
    # its handshake. Convert it back to a regular absolute Windows path.
    driver_dir = _node_compatible_windows_path(
        Path(configured).expanduser().resolve()
    )
    node_path = driver_dir / ("node.exe" if os.name == "nt" else "node")
    cli_path = driver_dir / "package" / "cli.js"
    if not node_path.is_file() or not cli_path.is_file():
        raise RuntimeError(
            "Bản cài Relay thiếu Patchright driver: "
            f"{node_path} hoặc {cli_path}. Hãy cài lại bản Relay đầy đủ."
        )

    def packaged_driver_executable() -> tuple[str, str]:
        return str(node_path), str(cli_path)

    from patchright._impl import _driver, _transport

    _driver.compute_driver_executable = packaged_driver_executable
    _transport.compute_driver_executable = packaged_driver_executable
    os.environ["PLAYWRIGHT_NODEJS_PATH"] = str(node_path)
    return node_path, cli_path
