from __future__ import annotations

import os
from pathlib import Path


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


def configure_packaged_playwright_driver() -> tuple[Path, Path] | None:
    """Point Playwright at the driver shipped beside the packaged backend."""
    configured = str(os.environ.get("DYNA_PLAYWRIGHT_DRIVER_DIR") or "").strip()
    if not configured:
        return None

    # Tauri's resource_dir uses a Windows verbatim path (``\\?\C:\...``).
    # CreateProcess accepts that form for node.exe, but Node interprets the
    # accompanying CLI script as ``C:`` and exits before Playwright can finish
    # its handshake. Convert it back to a regular absolute Windows path.
    driver_dir = _node_compatible_windows_path(
        Path(configured).expanduser().resolve()
    )
    node_path = driver_dir / ("node.exe" if os.name == "nt" else "node")
    cli_path = driver_dir / "package" / "cli.js"
    if not node_path.is_file() or not cli_path.is_file():
        raise RuntimeError(
            "Bản cài Relay thiếu Playwright driver: "
            f"{node_path} hoặc {cli_path}. Hãy cài lại bản Relay đầy đủ."
        )

    def packaged_driver_executable() -> tuple[str, str]:
        return str(node_path), str(cli_path)

    from playwright._impl import _driver, _transport

    _driver.compute_driver_executable = packaged_driver_executable
    _transport.compute_driver_executable = packaged_driver_executable
    os.environ["PLAYWRIGHT_NODEJS_PATH"] = str(node_path)
    return node_path, cli_path
