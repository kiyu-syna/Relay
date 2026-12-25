from __future__ import annotations

import json
import tempfile
from pathlib import Path
from threading import Lock
from time import monotonic

from core.patchright_runtime import sync_playwright
from services.browser.browser_runtime_service import (
    MANIFEST_NAME,
    BrowserRuntimeError,
    _runtime_id,
    browser_file_version,
    default_browser_runtime_root,
    install_browser_runtime,
    list_browser_runtimes,
    verify_browser_runtime,
)
from services.browser.fingerprint_chromium_installer import RUNTIME_ID, VERSION, installed_executable
from services.browser.local_chromium_config import resolve_fingerprint_executable


_PROBE_LOCK = Lock()
_PROBE_FILENAME = ".relay-runtime-probe.json"


def _probe_result(directory: Path) -> dict | None:
    try:
        value = json.loads((directory / _PROBE_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def local_runtime_catalog(destination_root: str | Path | None = None) -> list[dict]:
    root = Path(destination_root or default_browser_runtime_root()).resolve()
    executable = installed_executable(root)
    builtin = {
        "runtime_id": RUNTIME_ID, "kind": "fingerprint_chromium", "version": VERSION,
        "valid": executable is not None, "installed": executable is not None, "builtin": True,
        "executable_path": str(executable.resolve()) if executable else "", "root_dir": str(root / RUNTIME_ID),
        "probe": _probe_result(root / RUNTIME_ID),
    }
    return [builtin, *[
        {**row, "installed": row["valid"], "probe": _probe_result(Path(row["root_dir"]))}
        for row in list_browser_runtimes(root) if row["runtime_id"] != RUNTIME_ID
    ]]


def register_fingerprint_runtime(executable: str, runtime_id: str, destination_root: str | Path | None = None) -> dict:
    source = resolve_fingerprint_executable(executable)
    if not runtime_id.strip():
        version = browser_file_version(source)
        if not version:
            raise BrowserRuntimeError("Không đọc được phiên bản từ executable. Hãy nhập ID runtime.")
        runtime_id = f"fingerprint-{version}"
    if _runtime_id(runtime_id) == RUNTIME_ID:
        raise BrowserRuntimeError("ID này dành cho bản Fingerprint Chromium mặc định của Relay.")
    runtime = install_browser_runtime(source, runtime_id=runtime_id, destination_root=destination_root,
                                      kind="fingerprint_chromium")
    return {**runtime.to_dict(), "installed": True}


def resolve_catalog_runtime(runtime_id: str, destination_root: str | Path | None = None) -> tuple[Path, str]:
    runtime_id = _runtime_id(runtime_id)
    root = Path(destination_root or default_browser_runtime_root()).resolve()
    directory = root / runtime_id
    if directory.resolve().parent != root:
        raise BrowserRuntimeError("Runtime nằm ngoài thư mục của Relay.")
    if runtime_id == RUNTIME_ID:
        executable = installed_executable(root)
        if executable is None:
            raise BrowserRuntimeError("Chưa cài bản Fingerprint Chromium mặc định.")
        return executable.resolve(), "fingerprint_chromium"
    for row in list_browser_runtimes(root):
        if row["runtime_id"] == runtime_id and row["valid"] and Path(row["root_dir"]) == directory.resolve():
            return Path(row["executable_path"]), row["kind"]
    raise BrowserRuntimeError(f"Không tìm thấy runtime hợp lệ: {runtime_id}")


def probe_catalog_runtime(runtime_id: str, destination_root: str | Path | None = None) -> dict:
    executable, _kind = resolve_catalog_runtime(runtime_id, destination_root)
    resolved_id = _runtime_id(runtime_id)
    root = Path(destination_root or default_browser_runtime_root()).resolve() / resolved_id
    with _PROBE_LOCK:
        started = monotonic()
        checks = {"launch": False, "render": False, "close": False}
        result = {"runtime_id": resolved_id, "ok": False, "checks": checks, "version": "", "error": ""}
        try:
            if (executable.parent / MANIFEST_NAME).is_file():
                verify_browser_runtime(executable)
            with tempfile.TemporaryDirectory(prefix="relay-runtime-check-") as profile_dir, sync_playwright() as driver:
                context = driver.chromium.launch_persistent_context(
                    profile_dir, executable_path=str(executable), headless=True, timeout=15_000,
                    args=["--disable-background-networking"],
                )
                checks["launch"] = True
                try:
                    page = context.new_page()
                    page.set_content('''<main><h1>Relay runtime</h1><canvas width="4" height="4"></canvas></main>
                    <script>
                    const canvas = document.querySelector('canvas').getContext('2d');
                    canvas.fillStyle = '#246';
                    canvas.fillRect(0, 0, 4, 4);
                    if (canvas.getImageData(0, 0, 1, 1).data[3] === 255) {
                        document.querySelector('main').setAttribute('data-rendered', 'yes');
                    }
                    </script>''', timeout=5_000)
                    page.locator('main[data-rendered="yes"]').wait_for(timeout=5_000)
                    if not page.screenshot(timeout=5_000):
                        raise BrowserRuntimeError("Runtime không dựng được ảnh của trang kiểm tra.")
                    checks["render"] = True
                    connection = context.new_cdp_session(page)
                    try:
                        result["version"] = str(connection.send("Browser.getVersion").get("product", ""))
                    finally:
                        connection.detach()
                finally:
                    context.close()
                    checks["close"] = True
            result["ok"] = True
        except Exception as exc:
            result["error"] = str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__
        result["duration_ms"] = round((monotonic() - started) * 1000)
        temporary = root / f"{_PROBE_FILENAME}.tmp"
        temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        temporary.replace(root / _PROBE_FILENAME)
        return result
