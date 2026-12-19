"""Async page helpers shared by the uploaders (async twin of ``browser_utils`` and ``first_navigation``)."""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import time
import urllib.request
from typing import Any, Callable, Iterable

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core.utils import logger
from profile_automation.browser_utils import (
    CDP_FILE_CHOOSER_TIMEOUT_MS,
    PLAYWRIGHT_REMOTE_FILE_LIMIT_BYTES,
    _accepts_video_file,
    _attributes_to_dict,
)
from services.browser.browser_state_snapshot import _devtools_port, log_browser_state

FIRST_ATTEMPT_SECONDS = 25.0


async def _call(function: Callable[[], Any] | None) -> Any:
    if function is None:
        return None
    result = function()
    if inspect.isawaitable(result):
        result = await result
    return result


async def _set_files_via_cdp(page, paths: list[str], trigger_file_chooser=None, timeout_ms=60000, accepts=None) -> bool:
    """Let the browser process read the file paths itself, avoiding Playwright's 50 MB transfer."""
    session = await page.context.new_cdp_session(page)
    chooser_event: dict = {}
    intercept_enabled = False

    def on_file_chooser_opened(params):
        chooser_event.clear()
        chooser_event.update(params or {})

    try:
        if trigger_file_chooser is not None:
            session.on("Page.fileChooserOpened", on_file_chooser_opened)
            # Page events are only delivered to a session that enabled the domain.
            await session.send("Page.enable")
            await session.send("Page.setInterceptFileChooserDialog", {"enabled": True})
            intercept_enabled = True
            await _call(trigger_file_chooser)
            deadline = time.monotonic() + min(max(1, timeout_ms), CDP_FILE_CHOOSER_TIMEOUT_MS) / 1000
            while not chooser_event.get("backendNodeId") and time.monotonic() < deadline:
                await asyncio.sleep(0.1)
            backend_node_id = chooser_event.get("backendNodeId")
            if backend_node_id:
                await session.send("DOM.setFileInputFiles", {"files": paths, "backendNodeId": backend_node_id})
                return True

        document = await session.send("DOM.getDocument", {"depth": 1, "pierce": True})
        root_node_id = (document.get("root") or {}).get("nodeId")
        if not root_node_id:
            return False
        found = await session.send(
            "DOM.querySelectorAll", {"nodeId": root_node_id, "selector": 'input[type="file"]'}
        )
        for node_id in found.get("nodeIds") or []:
            attributes = _attributes_to_dict(
                (await session.send("DOM.getAttributes", {"nodeId": node_id})).get("attributes") or []
            )
            if accepts is not None and not accepts(attributes):
                continue
            await session.send("DOM.setFileInputFiles", {"files": paths, "nodeId": node_id})
            return True
        return False
    finally:
        if intercept_enabled:
            try:
                await session.send("Page.setInterceptFileChooserDialog", {"enabled": False})
            except Exception:
                pass
        try:
            await session.detach()
        except Exception:
            pass


async def set_files_background(
    page,
    file_paths: Iterable[str] | str,
    trigger_file_chooser=None,
    timeout_ms: int = 60000,
    *,
    accepts: Callable[[dict], bool] | None = None,
    file_input_selector: str = 'input[type="file"]',
) -> None:
    """Attach one or several files to the page without activating the browser or an OS dialog.

    ``trigger_file_chooser`` (sync or async) clicks whatever opens the chooser. ``accepts`` filters the file
    inputs by their attributes (default: video inputs only).
    """
    paths = [file_paths] if isinstance(file_paths, (str, os.PathLike)) else list(file_paths)
    absolute = [os.path.abspath(str(item)) for item in paths]
    for item in absolute:
        if not os.path.isfile(item):
            raise FileNotFoundError(item)
    accepts = accepts or _accepts_video_file
    total_size = sum(os.path.getsize(item) for item in absolute)
    cdp_error = None

    # A remote (GemLogin) connection would push the whole file over its websocket and hit Playwright's 30 s
    # timeout; DOM.setFileInputFiles makes Chromium read the local path directly.
    if trigger_file_chooser is not None or total_size > PLAYWRIGHT_REMOTE_FILE_LIMIT_BYTES:
        try:
            if await _set_files_via_cdp(page, absolute, trigger_file_chooser, timeout_ms, accepts):
                logger.info("Đã gắn tệp bằng đường dẫn nội bộ qua CDP: %s", absolute)
                return
        except Exception as exc:
            cdp_error = exc
            logger.debug("Gắn tệp qua CDP thất bại, đang thử Playwright: %s", exc)

    chooser_error = None
    if trigger_file_chooser is not None:
        try:
            async with page.expect_file_chooser(timeout=timeout_ms) as chooser_info:
                await _call(trigger_file_chooser)
            chooser = await chooser_info.value
            await chooser.set_files(absolute if len(absolute) > 1 else absolute[0], timeout=timeout_ms)
            return
        except Exception as exc:
            chooser_error = exc
            logger.debug("Không mở được hộp chọn tệp, đang thử gắn trực tiếp: %s", exc)

    inputs = page.locator(file_input_selector)
    for index in range(await inputs.count()):
        file_input = inputs.nth(index)
        try:
            attributes = {"accept": (await file_input.get_attribute("accept") or "")}
            if not accepts(attributes):
                continue
            await file_input.set_input_files(absolute)
            return
        except Exception as exc:
            logger.debug("Không thể gắn tệp vào ô chọn tệp thứ %s: %s", index, exc)

    try:
        if await _set_files_via_cdp(page, absolute, None, timeout_ms, accepts):
            logger.info("Đã gắn tệp vào ô chọn tệp nội bộ qua CDP: %s", absolute)
            return
    except Exception as exc:
        cdp_error = exc
        logger.debug("Gắn tệp vào ô chọn tệp qua CDP thất bại: %s", exc)

    if cdp_error is not None:
        raise RuntimeError(f"Không thể chọn tệp bằng Playwright hoặc CDP. Chi tiết CDP: {cdp_error}") from cdp_error
    if chooser_error is not None:
        raise RuntimeError("Không thể chọn tệp bằng file chooser hoặc input file.") from chooser_error
    raise RuntimeError("Không tìm thấy ô chọn tệp trên trang.")


async def set_video_file_background(page, video_path, trigger_file_chooser=None, timeout_ms=60000) -> None:
    await set_files_background(page, video_path, trigger_file_chooser, timeout_ms)


def _image_or_video_input(attributes: dict) -> bool:
    accept = str(attributes.get("accept") or "").lower()
    return not accept or any(token in accept for token in ("image", "video", "mp4", "png", "jpg", "jpeg", "*/*"))


async def set_media_files_background(page, file_paths, trigger_file_chooser=None, timeout_ms=60000) -> None:
    """Images and/or video (X, Instagram): any file input that accepts media."""
    await set_files_background(page, file_paths, trigger_file_chooser, timeout_ms, accepts=_image_or_video_input)


async def _open_through_chrome(page: Any, url: str, profile: dict, timeout_seconds: float) -> Any:
    """Let Chrome itself open ``url`` in a new tab (the DevTools HTTP endpoint) and return that tab as a page."""
    context = page.context
    known = list(context.pages)
    port = _devtools_port(profile)
    request = urllib.request.Request(f"http://127.0.0.1:{port}/json/new?{url}", method="PUT")
    await asyncio.to_thread(lambda: urllib.request.urlopen(request, timeout=5).read())
    deadline = time.monotonic() + timeout_seconds
    fresh = None
    while time.monotonic() < deadline and fresh is None:
        fresh = next((item for item in context.pages if item not in known), None)
        if fresh is None:
            await asyncio.sleep(0.2)
    if fresh is None:
        raise RuntimeError("Playwright không thấy tab mới do Chrome mở.")
    await fresh.wait_for_load_state("commit", timeout=max(1000, int((deadline - time.monotonic()) * 1000)))
    try:
        await page.close()
    except Exception:
        pass
    return fresh


async def goto_with_diagnostics(
    page: Any,
    url: str,
    *,
    wait_until: str,
    timeout_ms: int = 60000,
    label: str = "",
    profile: dict | None = None,
) -> Any:
    """Load ``url`` and return the page that holds it (see ``first_navigation.goto_with_diagnostics``)."""
    first_ms = min(timeout_ms, int(FIRST_ATTEMPT_SECONDS * 1000)) if profile else timeout_ms
    try:
        await page.goto(url, wait_until=wait_until, timeout=first_ms)
        return page
    except PlaywrightTimeoutError as timeout:
        await asyncio.to_thread(
            log_browser_state, f"{label or 'Trang'}: không tải được trang đầu", page=None, profile=profile, url=url
        )
        if not profile or first_ms >= timeout_ms:
            raise
        try:
            fresh = await _open_through_chrome(page, url, profile, (timeout_ms - first_ms) / 1000)
        except Exception as exc:
            logger.warning("[%s] Mở lại bằng tab do Chrome tạo cũng không được: %s", label or "Trang", exc)
            raise timeout
        logger.warning("[%s] Tab Playwright bị kẹt ở about:blank; đã chuyển sang tab do Chrome mở.", label or "Trang")
        return fresh


_CAPTCHA_SPECIFIC = ("#captcha_container", ".captcha_verify_container", ".tiktok-captcha-container")
_CAPTCHA_WILDCARD = ('[id*="captcha"]', '[class*="captcha"]')
_CAPTCHA_TEXTS = (
    "请完成验证", "滑动滑块", "点击按住", "拼图验证",
    "Verify to continue", "Drag the slider", "Xác minh để tiếp tục",
)


async def is_captcha_present(page) -> bool:
    """Async twin of ``browser_utils.is_captcha_present``: a visible, big-enough captcha box or its typical text."""
    try:
        for selector, minimum in [(s, 50) for s in _CAPTCHA_SPECIFIC] + [(s, 100) for s in _CAPTCHA_WILDCARD]:
            try:
                locator = page.locator(selector).first
                if await locator.is_visible():
                    box = await locator.bounding_box()
                    if box and box["width"] > minimum and box["height"] > minimum:
                        logger.info("is_captcha_present: Phát hiện captcha qua '%s'", selector)
                        return True
            except Exception:
                continue
        for text in _CAPTCHA_TEXTS:
            try:
                if await page.get_by_text(text, exact=False).first.is_visible():
                    logger.info("is_captcha_present: Phát hiện captcha qua text '%s'", text)
                    return True
            except Exception:
                continue
        return False
    except Exception as exc:
        logger.debug("is_captcha_present: Lỗi tổng quát khi kiểm tra captcha: %s", exc)
        return False
