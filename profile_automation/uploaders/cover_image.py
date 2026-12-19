"""Best-effort custom cover (thumbnail) for platforms whose upload page accepts one.

A cover is a nicety: whatever goes wrong here (button renamed, dialog missing, upload refused) is
logged as a warning and the video is still published with the platform's own default cover.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from core.utils import logger
from services.browser import async_wait

IMAGE_INPUT = 'input[type="file"][accept*="image"], input[type="file"][accept*=".jpg"], input[type="file"][accept*=".png"]'

COVER_KEY = "_runtime_cover_path"


def cover_path_of(profile: dict) -> str:
    """The cover image chosen for this job, or "" when there is none or the file is gone."""
    path = str((profile or {}).get(COVER_KEY) or "").strip()
    return path if path and Path(path).is_file() else ""


async def _click_text(page, pattern: str, *, timeout_ms: int = 4000) -> bool:
    locator = page.get_by_text(re.compile(pattern, re.IGNORECASE)).first
    try:
        await locator.wait_for(state="visible", timeout=timeout_ms)
        await locator.click(timeout=timeout_ms)
        return True
    except Exception:  # noqa: BLE001 - optional step
        return False


async def apply_cover_image(
    page,
    cover_path: str,
    *,
    platform: str,
    progress: Callable[..., None],
    step: int,
    open_pattern: str = "",
    tab_pattern: str = "",
    confirm_pattern: str = "",
    input_selector: str = IMAGE_INPUT,
) -> bool:
    """Put ``cover_path`` on the page's cover editor. Returns True when the file was handed to the page."""
    if not cover_path:
        return False
    try:
        if open_pattern and not await _click_text(page, open_pattern):
            progress(step, "Không tìm thấy nút đặt ảnh bìa trên %s; dùng ảnh bìa mặc định.", platform, level="warning")
            return False
        if open_pattern:
            await async_wait.sleep(1.0)
        if tab_pattern:
            await _click_text(page, tab_pattern, timeout_ms=2500)
            await async_wait.sleep(0.5)
        field = page.locator(input_selector).last
        await field.set_input_files(cover_path, timeout=15000)
        await async_wait.sleep(1.5)
        if confirm_pattern:
            await _click_text(page, confirm_pattern, timeout_ms=5000)
            await async_wait.sleep(1.0)
        progress(step, "Đã đặt ảnh bìa riêng cho %s.", platform)
        return True
    except Exception as exc:  # noqa: BLE001 - the video must still be published
        logger.warning("Không đặt được ảnh bìa trên %s: %s", platform, exc)
        progress(step, "Không đặt được ảnh bìa trên %s (%s); dùng ảnh bìa mặc định.", platform, str(exc).splitlines()[0][:100], level="warning")
        return False
