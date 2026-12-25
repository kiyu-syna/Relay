"""Open an upload site and, when the page never loads, record the state of the browser."""

import json
import time
import urllib.request
from typing import Any

from patchright.sync_api import TimeoutError as PatchrightTimeoutError

from core.utils import logger
from services.browser.browser_state_snapshot import _devtools_port, log_browser_state

FIRST_ATTEMPT_SECONDS = 25.0


def _open_through_chrome(page: Any, url: str, profile: dict, timeout_seconds: float) -> Any:
    """Let Chrome itself open ``url`` in a new tab (the DevTools HTTP endpoint) and return that tab as a page.

    A tab created by Patchright can sit on about:blank with a loading spinner and never take a navigation, while
    Chrome opening the same address on its own loads it at once. The stuck tab is closed only once the new one is
    in hand, so a failure here leaves everything as it was.
    """
    context = page.context
    known = list(context.pages)
    port = _devtools_port(profile)
    request = urllib.request.Request(f"http://127.0.0.1:{port}/json/new?{url}", method="PUT")
    urllib.request.urlopen(request, timeout=5).read()
    deadline = time.monotonic() + timeout_seconds
    fresh = None
    while time.monotonic() < deadline and fresh is None:
        fresh = next((item for item in context.pages if item not in known), None)
        if fresh is None:
            page.wait_for_timeout(200)  # keeps Patchright's events flowing
    if fresh is None:
        raise RuntimeError("Patchright không thấy tab mới do Chrome mở.")
    fresh.wait_for_load_state("commit", timeout=max(1000, int((deadline - time.monotonic()) * 1000)))
    try:
        page.close()
    except Exception:
        pass
    return fresh


def goto_with_diagnostics(
    page: Any,
    url: str,
    *,
    wait_until: str,
    timeout_ms: int = 60000,
    label: str = "",
    profile: dict | None = None,
) -> Any:
    """Load ``url`` and return the page that holds it.

    A tab that does not take the navigation within ``FIRST_ATTEMPT_SECONDS`` is logged with the browser's state
    (tabs, Chrome processes, a test load of the same page by Chrome itself) and replaced by a tab Chrome opens
    itself. If that does not work either, the original timeout is raised unchanged so the upload fails the usual way.
    """
    first_ms = min(timeout_ms, int(FIRST_ATTEMPT_SECONDS * 1000)) if profile else timeout_ms
    try:
        page.goto(url, wait_until=wait_until, timeout=first_ms)
        return page
    except PatchrightTimeoutError as timeout:
        log_browser_state(f"{label or 'Trang'}: không tải được trang đầu", page=page, profile=profile, url=url)
        if not profile or first_ms >= timeout_ms:
            raise
        try:
            fresh = _open_through_chrome(page, url, profile, (timeout_ms - first_ms) / 1000)
        except Exception as exc:
            logger.warning("[%s] Mở lại bằng tab do Chrome tạo cũng không được: %s", label or "Trang", exc)
            raise timeout
        logger.warning("[%s] Tab Patchright bị kẹt ở about:blank; đã chuyển sang tab do Chrome mở.", label or "Trang")
        return fresh
