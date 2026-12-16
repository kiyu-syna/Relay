"""Keeps a recent picture of each upload page, so whoever started a publish can watch it.

An uploader calls ``watch`` with its page. The waits it already makes (``shared_browser_pump.sleep``)
then call ``tick``, which saves ``runtime/state/live/<name>.jpg`` every few seconds. It works the same
with the browser shown or headless. Pictures are taken on the uploader's own thread, as Playwright
requires, and a failed one is ignored.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import core.config as config

logger = logging.getLogger(__name__)
INTERVAL_SECONDS = 5.0
_local = threading.local()


def live_dir() -> Path:
    return Path(config.BASE_DIR) / "runtime" / "state" / "live"


def watch(page, name: str) -> None:
    _local.page = page
    _local.path = live_dir() / f"{name}.jpg"
    _local.taken_at = 0.0


def tick(*, now: bool = False) -> None:
    page = getattr(_local, "page", None)
    if page is None:
        return
    if not now and time.monotonic() - _local.taken_at < INTERVAL_SECONDS:
        return
    _local.taken_at = time.monotonic()
    try:
        if page.url == "about:blank":
            return
        image = page.screenshot(type="jpeg", quality=55, scale="css", timeout=4000)
        _local.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = _local.path.with_suffix(".tmp")
        temporary.write_bytes(image)
        os.replace(temporary, _local.path)
    except Exception as exc:  # noqa: BLE001 - a picture must never fail or slow an upload further
        logger.debug("Không chụp được trạng thái đăng: %s", exc)


def stop() -> None:
    """Take one last picture (the result, or the error) and stop watching."""
    tick(now=True)
    _local.page = None
