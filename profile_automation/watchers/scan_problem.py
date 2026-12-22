"""Why a profile page gave no videos, when the page itself says so (CAPTCHA, sign-in, check)."""
from __future__ import annotations

from core.utils import logger


def page_problem(page, name: str) -> str:
    """A message for the person when ``page`` is blocked by something only they can clear; "" otherwise."""
    try:
        url = str(page.url or "").casefold()
    except Exception:  # noqa: BLE001 - a closed page has nothing to say
        return ""
    if any(part in url for part in ("/checkpoint", "/challenge", "verify")):
        return f"{name} đang yêu cầu xác minh tài khoản trên trình duyệt của hồ sơ. Mở trình duyệt của hồ sơ và tự hoàn tất."
    if "/login" in url or "passport" in url:
        return f"{name} chưa đăng nhập hoặc đã hết phiên trên trình duyệt của hồ sơ. Mở trình duyệt của hồ sơ và đăng nhập lại."
    try:
        from profile_automation.browser_utils import is_captcha_present

        if is_captcha_present(page):
            return f"{name} đang hiện CAPTCHA khi quét kênh. Mở trình duyệt của hồ sơ và tự giải; Relay không vượt CAPTCHA."
    except Exception as exc:  # noqa: BLE001
        logger.debug("Không kiểm tra được CAPTCHA trên trang %s: %s", name, exc)
    return ""
