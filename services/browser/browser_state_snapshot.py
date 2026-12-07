"""A short picture of a profile's browser, taken when a page will not load.

A tab that stays on ``about:blank`` and cannot even be screenshotted means the connection to Chromium is
not being serviced, and the usual logs say nothing about why. This records what can be read without
talking to the stuck browser: the tabs Playwright knows about, the threads that keep the browser serviced,
the Chrome processes of the profile (state and CPU), the active-session bookkeeping and the machine's DNS.
Every part is best effort; the snapshot never raises.
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
import traceback
import urllib.request
from typing import Any
from urllib.parse import urlparse

from core.utils import logger


def _safe(read, default: Any = None) -> Any:
    try:
        return read()
    except Exception as exc:  # noqa: BLE001 - a diagnostic must not fail the upload
        return default if default is not None else f"<{type(exc).__name__}: {exc}>"


def _tabs(context) -> list[dict[str, Any]]:
    tabs = []
    for page in list(getattr(context, "pages", []) or []):
        tabs.append(
            {
                "url": str(_safe(lambda page=page: page.url, "")),
                "closed": bool(_safe(lambda page=page: page.is_closed(), False)),
            }
        )
    return tabs


def _threads() -> dict[str, Any]:
    names = [thread.name for thread in threading.enumerate()]
    return {
        "total": len(names),
        "keepers": [name for name in names if name.startswith("chromium-keeper")],
        "watchdog_alive": any(name == "playwright-driver-watchdog" for name in names),
    }


def _thread_stacks(depth: int = 7) -> dict[str, list[str]]:
    """Where every thread is right now. A thread that is not inside a Playwright call is not servicing
    its browser connection, which is what leaves other tabs of the same browser stuck on about:blank."""
    names = {thread.ident: thread.name for thread in threading.enumerate()}
    stacks: dict[str, list[str]] = {}
    for ident, frame in sys._current_frames().items():
        name = names.get(ident)
        if not name or name == threading.current_thread().name:
            continue
        frames = traceback.extract_stack(frame)[-depth:]
        stacks[f"{name}#{ident}"] = [
            f"{item.filename.replace(chr(92), '/').rsplit('/', 2)[-2]}/{item.filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{item.lineno} {item.name}"
            for item in frames
        ]
    return stacks


def _processes(profile: dict[str, Any]) -> list[dict[str, Any]]:
    from services.browser.local_chromium_browser_service import get_local_chromium_processes

    rows = []
    for process in get_local_chromium_processes(profile)[:12]:
        rows.append(
            {
                "pid": process.pid,
                "status": _safe(process.status, ""),
                "cpu_percent": _safe(lambda process=process: process.cpu_percent(interval=0.1), None),
                "memory_mb": _safe(lambda process=process: round(process.memory_info().rss / 1048576), None),
                "threads": _safe(process.num_threads, None),
            }
        )
    return rows


def _active_session(profile: dict[str, Any]) -> dict[str, Any]:
    from services.browser import local_chromium_browser_service as service
    from services.browser.local_chromium_config import resolve_local_chromium_config

    key = resolve_local_chromium_config(profile).key
    with service._ACTIVE_SESSION_CONDITION:
        session = service._ACTIVE_SESSIONS.get(key)
        return dict(session) if session else {}


def _devtools_port(profile: dict[str, Any]) -> str:
    from services.browser.local_chromium_config import resolve_local_chromium_config

    path = resolve_local_chromium_config(profile).user_data_dir / "DevToolsActivePort"
    return path.read_text(encoding="utf-8").split()[0]


def _chrome_probe(profile: dict[str, Any], url: str = "https://example.com", wait_seconds: float = 8.0) -> dict[str, Any]:
    """Ask Chrome itself (its HTTP debugging endpoint, not Playwright) to open a tab on ``url``.

    ``loaded`` is true when the tab leaves about:blank within ``wait_seconds``; ``url`` and ``title`` say
    where it ended up (an error page such as chrome-error://chromewebdata/ means the network failed).
    Probing the page that stalled, not just a neutral site, tells a host-specific network problem from a
    browser or connection problem.
    """
    port = _devtools_port(profile)
    base = f"http://127.0.0.1:{port}"
    started = time.monotonic()

    def call(path: str, method: str = "GET"):
        request = urllib.request.Request(f"{base}{path}", method=method)
        return json.loads(urllib.request.urlopen(request, timeout=3).read().decode("utf-8") or "null")

    target = call(f"/json/new?{url}", "PUT")
    target_id = target["id"]
    loaded = False
    title = ""
    final_url = ""
    try:
        while time.monotonic() - started < wait_seconds:
            for item in call("/json/list"):
                if item.get("id") == target_id:
                    title = str(item.get("title") or "")
                    final_url = str(item.get("url") or "")
                    loaded = bool(final_url) and final_url != "about:blank" and bool(title)
            if loaded:
                break
            time.sleep(0.25)
    finally:
        try:
            urllib.request.urlopen(f"{base}/json/close/{target_id}", timeout=3).read()
        except Exception:  # noqa: BLE001
            pass
    return {
        "loaded": loaded,
        "seconds": round(time.monotonic() - started, 2),
        "url": final_url[:120],
        "title": title[:60],
    }


def _probes(profile: dict[str, Any], url: str) -> dict[str, Any]:
    """The stalled page itself, plus a neutral site when that one did not load."""
    result = {"target": _chrome_probe(profile, url or "https://example.com")}
    if url and not result["target"]["loaded"]:
        result["control"] = _chrome_probe(profile, "https://example.com")
    return result


def _dns(url: str) -> dict[str, Any]:
    host = urlparse(url).hostname or ""
    if not host:
        return {}
    started = time.monotonic()
    try:
        addresses = sorted({item[4][0] for item in socket.getaddrinfo(host, 443)})[:4]
        return {"host": host, "ok": True, "seconds": round(time.monotonic() - started, 2), "addresses": addresses}
    except OSError as exc:
        return {"host": host, "ok": False, "seconds": round(time.monotonic() - started, 2), "error": str(exc)}


def snapshot_browser_state(*, page=None, profile: dict[str, Any] | None = None, url: str = "") -> dict[str, Any]:
    """Read-only facts about the browser behind ``page``; every value is best effort."""
    context = _safe(lambda: page.context, None) if page is not None else None
    snapshot: dict[str, Any] = {
        "page_url": str(_safe(lambda: page.url, "")) if page is not None else "",
        "tabs": _safe(lambda: _tabs(context), []) if context is not None else [],
        "threads": _safe(_threads, {}),
        "thread_stacks": _safe(_thread_stacks, {}),
        "dns": _safe(lambda: _dns(url), {}),
    }
    if profile:
        snapshot["processes"] = _safe(lambda: _processes(profile), [])
        snapshot["active_session"] = _safe(lambda: _active_session(profile), {})
        snapshot["chrome_probe"] = _safe(lambda: _probes(profile, url), {})
    return snapshot


def log_browser_state(label: str, *, page=None, profile: dict[str, Any] | None = None, url: str = "") -> dict[str, Any]:
    snapshot = snapshot_browser_state(page=page, profile=profile, url=url)
    logger.warning(
        "[Chẩn đoán trình duyệt] %s | %s",
        label,
        json.dumps(snapshot, ensure_ascii=False, default=str),
    )
    return snapshot
