"""Facebook Reels uploader (async).

Drives the page composer: Photo/video -> wait for 100% -> Next until the caption box -> Post. The Reel's link comes
from the profile's Reels tab, read in a second tab before and after posting.
"""
from __future__ import annotations

import re
import sys
import time
from urllib.parse import parse_qs, urlparse

from core.utils import logger
from profile_automation.async_browser_utils import goto_with_diagnostics, set_video_file_background
from profile_automation.uploaders.cover_image import apply_cover_image, cover_path_of
from profile_automation.uploaders.async_base import AsyncUploader, UploadContext
from profile_automation.uploaders.facebook_photos import publish_photos
from profile_automation.uploaders.photo_post import images_of, validate_photos
from services.browser import async_wait


DEFAULT_PROFILE_URL = "https://www.facebook.com/me"
FACEBOOK_PUBLISH_SUCCESS_TEXTS = (
    "Your reel is being published",
    "Your reel was published",
    "Reel published",
    "View reel",
    "Thước phim của bạn đang được đăng",
    "Đã đăng thước phim",
    "Xem thước phim",
    "Bài viết của bạn đang được xử lý",
    "Chúng tôi sẽ thông báo khi có thể xem bài viết",
    "Your post is being processed",
    "We'll notify you when it's ready to view",
    "Bài viết của bạn đã được đăng",
    "Đã đăng bài viết",
    "Your post was published",
    "Post published",
    "Video của bạn đang được xử lý",
    "Your video is being processed",
    "Đang xử lý bài viết",
    "Thước phim của bạn đang được xử lý",
    "Your reel is being processed",
    "Thước phim của bạn đã được đăng",
    "Đã tải bài viết lên",
    "Đã tải video lên",
    "Bài viết của bạn đã được chia sẻ",
    "Your post was shared",
    "Đã chia sẻ bài viết",
    "Đã chia sẻ lên bảng feed",
    "Shared to Feed",
)


FACEBOOK_CHECKPOINT_MESSAGE = (
    "Facebook đang khoá hoặc đòi xác minh tài khoản này. Mở khoá bằng thiết bị bạn vẫn dùng rồi mới đăng lại."
)


def _raise_if_checkpoint(page) -> None:
    """Facebook moves a locked account to /checkpoint/; nothing the upload waits for will appear there."""
    if "/checkpoint/" in str(page.url):
        raise RuntimeError(FACEBOOK_CHECKPOINT_MESSAGE)


REEL_LINK_PATTERN = re.compile(r"/reel/(\d+)")
# Facebook can take over a minute to put the reel up after it says "being processed".
REEL_LOOKUP_SECONDS = 150
REEL_CLOCK_SLACK_SECONDS = 120
REEL_LOOKUP_RELOAD_SECONDS = 8


def reels_tab_url(profile_page_url: str) -> str:
    """The Reels tab of the page whose profile URL Facebook redirected ``/me`` to."""
    parsed = urlparse(str(profile_page_url or ""))
    if not parsed.netloc.endswith("facebook.com"):
        return ""
    if parsed.path.rstrip("/").endswith("profile.php"):
        page_id = parse_qs(parsed.query).get("id", [""])[0]
        return f"https://www.facebook.com/profile.php?id={page_id}&sk=reels_tab" if page_id else ""
    name = parsed.path.strip("/").split("/")[0]
    return f"https://www.facebook.com/{name}/reels" if name else ""


def reel_ids_from_hrefs(hrefs) -> list[str]:
    """Reel ids in page order, without repeats."""
    ids: list[str] = []
    for href in hrefs or ():
        match = REEL_LINK_PATTERN.search(str(href or ""))
        if match and match.group(1) not in ids:
            ids.append(match.group(1))
    return ids


def reel_created_at(html: str, reel_id: str) -> int:
    """When reel ``reel_id`` was made (Unix seconds), from its own page; 0 when the page does not say.

    The page also carries the next reels of the feed, so only a date right after this reel's own id counts.
    """
    for match in re.finditer(r'"creation_time":(\d{9,11})\b', str(html or "")):
        if f'"id":"{reel_id}"' in html[max(0, match.start() - 3000):match.start()]:
            return int(match.group(1))
    return 0


FACEBOOK_THUMBNAIL_BUTTON = r"^\s*(Chọn hình thu nhỏ|Choose thumbnail|Select thumbnail|Upload thumbnail|Add thumbnail)"
FACEBOOK_THUMBNAIL_INPUT = 'div[role="dialog"] input[type="file"][accept=".png,.jpg,.jpeg"]'


async def _close_page_quietly(page) -> None:
    if page is None:
        return
    try:
        if not page.is_closed():
            await page.close()
    except Exception:
        pass


async def _has_visible_match(locator) -> bool:
    for index in range(await locator.count()):
        try:
            if await locator.nth(index).is_visible():
                return True
        except Exception:
            continue
    return False


async def _has_enabled_visible_aria_button(page, labels: tuple[str, ...]) -> bool:
    for label in labels:
        buttons = page.locator(f'[role="button"][aria-label="{label}"]')
        for index in range(await buttons.count()):
            try:
                button = buttons.nth(index)
                if await button.is_visible() and await button.get_attribute("aria-disabled") != "true":
                    return True
            except Exception:
                continue
    return False


async def _find_visible_aria_button(page, labels: tuple[str, ...], timeout_ms: int):
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        for label in labels:
            buttons = page.locator(f'[role="button"][aria-label="{label}"]')
            for index in range(await buttons.count()):
                button = buttons.nth(index)
                try:
                    if await button.is_visible() and await button.get_attribute("aria-disabled") != "true":
                        return button
                except Exception:
                    continue
        await async_wait.sleep(0.5)
    raise TimeoutError(f"Không tìm thấy nút đang hoạt động: {', '.join(labels)}")


async def _click_aria_button(page, labels: tuple[str, ...], timeout_ms: int = 60000) -> None:
    button = await _find_visible_aria_button(page, labels, timeout_ms)
    await button.scroll_into_view_if_needed()
    await button.click(force=True)


async def _click_visible_text_button(
    page,
    labels: tuple[str, ...],
    timeout_ms: int = 60000,
    required: bool = True,
) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        for label in labels:
            matches = page.get_by_text(label, exact=True)
            for index in range(await matches.count()):
                text_element = matches.nth(index)
                try:
                    if not await text_element.is_visible():
                        continue
                    clickable = text_element.locator("xpath=ancestor::*[@role='button' or @tabindex='0'][1]")
                    target = clickable.first if await clickable.count() else text_element
                    if await target.get_attribute("aria-disabled") == "true":
                        continue
                    await target.scroll_into_view_if_needed()
                    await target.click(force=True)
                    return True
                except Exception:
                    continue
        await async_wait.sleep(0.5)
    if required:
        raise TimeoutError(f"Không tìm thấy nút đang hoạt động: {', '.join(labels)}")
    return False




async def _read_reel_ids(page) -> list[str]:
    await page.mouse.wheel(0, 1200)
    await async_wait.sleep(1.5)
    return reel_ids_from_hrefs(
        await page.evaluate("() => [...document.querySelectorAll('a[href*=\"/reel/\"]')].map(a => a.href)")
    )


async def _open_reels_tab(session, url: str):
    """Start loading the Reels tab so it is ready by the time the video has uploaded. None when it fails."""
    if not url:
        return None
    tab = None
    try:
        tab = await session.new_page()
        await tab.goto(url, wait_until="commit", timeout=45000)
        return tab
    except Exception as exc:  # noqa: BLE001 - the link is a bonus; it must never fail the upload
        logger.debug("Không mở được danh sách Reels: %s", exc)
        await _close_page_quietly(tab)
        return None


async def _read_opened_reels_tab(tab) -> list[str] | None:
    if tab is None:
        return None
    try:
        await tab.wait_for_load_state("domcontentloaded", timeout=45000)
        await async_wait.wait_until(
            lambda: _has_reel_links(tab), 5, step=0.5
        )
        return await _read_reel_ids(tab)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Không đọc được danh sách Reels: %s", exc)
        return None
    finally:
        await _close_page_quietly(tab)


async def _has_reel_links(tab) -> bool:
    return await tab.locator('a[href*="/reel/"]').count() > 0


async def _snapshot_reels(session, url: str) -> list[str] | None:
    """Reel ids currently on the Reels tab, read in a separate tab. None when it could not be read."""
    if not url:
        return None
    tab = None
    try:
        tab = await session.new_page()
        await tab.goto(url, wait_until="domcontentloaded", timeout=45000)
        await async_wait.sleep(5)
        return await _read_reel_ids(tab)
    except Exception as exc:  # noqa: BLE001 - the link is a bonus; it must never fail the upload
        logger.debug("Không đọc được danh sách Reels: %s", exc)
        return None
    finally:
        await _close_page_quietly(tab)


async def _reel_date(session, reel_id: str) -> int:
    tab = None
    try:
        tab = await session.new_page()
        response = await tab.goto(
            f"https://www.facebook.com/reel/{reel_id}", wait_until="domcontentloaded", timeout=45000
        )
        return reel_created_at(await response.text(), reel_id) if response else 0
    except Exception as exc:  # noqa: BLE001 - the link is a bonus; it must never fail the upload
        logger.debug("Không đọc được ngày tạo của Reel %s: %s", reel_id, exc)
        return 0
    finally:
        await _close_page_quietly(tab)


async def _find_new_reel_url(session, url: str, before: list[str] | None, posted_at: float, progress) -> str:
    """After posting, wait for the new reel to show up on the Reels tab and return its URL.

    The tab loads a varying number of reels, so one missing from ``before`` may well be months old (seen live: a
    July reel was recorded for a December upload). Only a reel made after Post was pressed is the new one.
    """
    if not url:
        return ""
    older = set(before or ())
    deadline = time.monotonic() + REEL_LOOKUP_SECONDS
    while time.monotonic() < deadline:
        after = await _snapshot_reels(session, url) or []
        for reel_id in [item for item in after if item not in older][:3]:  # the newest come first
            created = await _reel_date(session, reel_id)
            if created >= posted_at - REEL_CLOCK_SLACK_SECONDS:
                found = f"https://www.facebook.com/reel/{reel_id}"
                progress(7, "Link Reel Facebook: %s", found)
                return found
            if created:
                older.add(reel_id)
        await async_wait.sleep(REEL_LOOKUP_RELOAD_SECONDS)
    progress(7, "Chưa thấy Reel mới trong danh sách sau %s giây; bỏ qua link.", REEL_LOOKUP_SECONDS, level="warning")
    return ""


async def _facebook_publish_confirmation_signal(page) -> str:
    for text in FACEBOOK_PUBLISH_SUCCESS_TEXTS:
        try:
            if await _has_visible_match(page.get_by_text(text, exact=False)):
                return f'text="{text}"'
        except Exception:
            continue
    try:
        current_url = str(page.url or "")
    except Exception:
        current_url = ""
    if "/reel/" in current_url.casefold():
        return f'url="{current_url}"'

    try:
        alerts = page.locator('div[role="alert"], div[data-visualcompletion="ignore-dynamic"]')
        for index in range(min(await alerts.count(), 8)):
            alert_text = (await alerts.nth(index).inner_text(timeout=200)).strip()
            if any(
                kw in alert_text.casefold()
                for kw in (
                    "đang được xử lý",
                    "being processed",
                    "đã đăng",
                    "was published",
                    "published",
                    "đã chia sẻ",
                    "was shared",
                    "thông báo khi có thể xem",
                    "ready to view",
                )
            ):
                return f'toast="{alert_text[:60]}"'
    except Exception:
        pass

    try:
        composer_dialog = page.locator(
            'div[role="dialog"]:has([aria-label="Đăng"]), '
            'div[role="dialog"]:has([aria-label="Post"]), '
            'div[role="dialog"]:has([aria-label="Publish"])'
        )
        if await composer_dialog.count() == 0 or not await composer_dialog.first.is_visible():
            main_indicators = page.locator(
                '[aria-label="Ảnh/video"], [aria-label="Photo/video"], '
                '[aria-label="Tạo bài viết"], [aria-label="Create post"]'
            )
            if await main_indicators.count() > 0 and await main_indicators.first.is_visible():
                return 'dialog_closed="composer dismissed"'
    except Exception:
        pass

    return ""


async def _wait_for_facebook_publish_confirmation(
    page,
    timeout_seconds: float = 45,
) -> str:
    deadline = time.monotonic() + max(0, float(timeout_seconds))
    while True:
        signal = await _facebook_publish_confirmation_signal(page)
        if signal:
            return signal
        if time.monotonic() >= deadline:
            return ""
        await async_wait.sleep(2)


SAFE_VERDICT_TEXTS = (
    "Thước phim của bạn an toàn để đăng!",
    "Your reel is safe to publish",
    # The one-page composer (2026) words its verdict as a copyright result instead.
    "không phát hiện vấn đề nào về bản quyền",
    "didn't find any copyright issues",
    "No copyright issues",
)


def _safe_verdict(page):
    """Facebook's "this reel is fine to publish" notice, in whichever wording the composer currently shows."""
    locator = page.get_by_text(SAFE_VERDICT_TEXTS[0], exact=False)
    for text in SAFE_VERDICT_TEXTS[1:]:
        locator = locator.or_(page.get_by_text(text, exact=False))
    return locator


async def _wait_for_upload_complete(page, timeout_seconds: int = 900, on_progress=None) -> None:
    complete = page.locator(
        'div:has(> span > i[aria-label="Đã tải lên xong"]):has-text("100%"), '
        'div:has(> span > i[aria-label="Upload complete"]):has-text("100%")'
    )
    deadline = time.monotonic() + timeout_seconds
    last_log_at = 0.0
    while time.monotonic() < deadline:
        _raise_if_checkpoint(page)
        try:
            if await _has_visible_match(complete):
                return
            # The one-page reel composer shows no "100%" row. Its safety verdict
            # together with a usable button means the file is there.
            if await _has_visible_match(_safe_verdict(page)) and await _has_enabled_visible_aria_button(
                page, ("Đăng", "Post", "Publish", "Tiếp", "Next")
            ):
                return
        except Exception:
            pass
        now = time.monotonic()
        if on_progress is not None and now - last_log_at >= 30:
            elapsed = int(timeout_seconds - max(0, deadline - now))
            on_progress(elapsed, timeout_seconds)
            last_log_at = now
        await async_wait.sleep(1)
    raise TimeoutError("Facebook không báo tải video xong 100% trong thời gian chờ.")


async def _wait_for_reel_safe(page, timeout_seconds: int = 900, on_progress=None) -> None:
    safe_messages = _safe_verdict(page)
    deadline = time.monotonic() + timeout_seconds
    last_log_at = 0.0
    while time.monotonic() < deadline:
        _raise_if_checkpoint(page)
        try:
            if await _has_visible_match(safe_messages):
                return
            # Facebook does not consistently render the old "safe to publish"
            # sentence anymore. An enabled Next button is the stable UI signal
            # that the upload/processing gate has finished and the reel can move
            # to the next composer screen.
            if await _has_enabled_visible_aria_button(page, ("Tiếp", "Next")):
                return
        except Exception:
            pass
        now = time.monotonic()
        if on_progress is not None and now - last_log_at >= 30:
            elapsed = int(timeout_seconds - max(0, deadline - now))
            on_progress(elapsed, timeout_seconds)
            last_log_at = now
        await async_wait.sleep(1)
    raise TimeoutError("Facebook không xác nhận thước phim an toàn trong thời gian chờ.")


class FacebookUploader(AsyncUploader):
    platform = "facebook"
    label = "Facebook"
    entry_url = DEFAULT_PROFILE_URL
    total_steps = 7

    def validate(self, ctx: UploadContext) -> None:
        if images_of(ctx.profile):
            validate_photos(images_of(ctx.profile))

    async def publish(self, ctx: UploadContext, upload_path: str) -> str:
        page = ctx.page
        session = ctx.session
        progress = ctx.progress
        if images_of(ctx.profile):
            return await publish_photos(sys.modules[__name__], ctx, images_of(ctx.profile))
        reels_tab = None
        try:
            progress(3, "Đang mở trang Facebook: %s", DEFAULT_PROFILE_URL)
            page = ctx.page = await goto_with_diagnostics(
                page, DEFAULT_PROFILE_URL, wait_until="domcontentloaded", label="Facebook", profile=ctx.profile
            )
            _raise_if_checkpoint(page)
            progress(3, "Trang Facebook đã tải xong.")
            reels_url = reels_tab_url(page.url)
            reels_tab = await _open_reels_tab(session, reels_url)

            progress(4, "Đang đưa tệp video vào trình soạn Facebook Reels.")
            await set_video_file_background(
                page, upload_path, lambda: _click_aria_button(page, ("Ảnh/video", "Photo/video"), timeout_ms=60000)
            )
            progress(4, "Facebook đã nhận tệp; đang chờ tải lên 100%%.")
            await _wait_for_upload_complete(
                page,
                on_progress=lambda elapsed, timeout: progress(4, "Vẫn đang tải video (%s/%s giây).", elapsed, timeout),
            )
            progress(4, "Facebook xác nhận tải video xong 100%%.")

            progress(5, "Đang chờ Facebook xử lý và kiểm tra thước phim.")
            await _wait_for_reel_safe(
                page,
                on_progress=lambda elapsed, timeout: progress(
                    5, "Vẫn đang chờ kiểm tra thước phim (%s/%s giây).", elapsed, timeout
                ),
            )
            progress(5, "Facebook cho phép chuyển sang bước tiếp theo.")

            caption_box = page.locator(
                'div[contenteditable="true"][role="textbox"][aria-placeholder="Mô tả thước phim của bạn..."]:visible, '
                'div[contenteditable="true"][role="textbox"][aria-placeholder="Describe your reel..."]:visible'
            ).first
            # A "Tiếp" click can be swallowed while Facebook re-renders the dialog,
            # leaving it on "Chỉnh sửa thước phim". Keep clicking until the caption box shows.
            for step in range(6):
                if await _has_visible_match(caption_box):
                    break
                await _click_aria_button(page, ("Tiếp", "Next"), timeout_ms=60000)
                progress(6, "Đã nhấn Tiếp lần %s.", step + 1)
                for _ in range(8):
                    await async_wait.sleep(0.5)
                    if await _has_visible_match(caption_box):
                        break
            await caption_box.wait_for(state="visible", timeout=30000)
            await caption_box.click()
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            caption = ctx.caption()
            if caption:
                await page.keyboard.insert_text(caption)
            use_original = bool(ctx.profile.get("_runtime_use_original_desc", False) or ctx.config.get("use_original_desc", False))
            progress(6, "Đã nhập mô tả (%s ký tự, nguồn=%s).", len(caption), "mô tả gốc" if use_original else "mô tả cấu hình")

            # Only the thumbnail dialog's own input: the others here belong to the post's media, the comment
            # boxes or the account's profile cover.
            await apply_cover_image(
                page,
                cover_path_of(ctx.profile),
                platform="Facebook",
                progress=progress,
                step=6,
                open_pattern=FACEBOOK_THUMBNAIL_BUTTON,
                input_selector=FACEBOOK_THUMBNAIL_INPUT,
            )

            reels_before = await _read_opened_reels_tab(reels_tab)  # must be read before posting
            reels_tab = None
            progress(7, "Đang tìm và nhấn nút Đăng Facebook Reels.")
            ctx.mark_submitted()
            posted_at = time.time()
            await _click_aria_button(page, ("Đăng", "Post", "Publish"), timeout_ms=60000)
            progress(7, "Đã nhấn Đăng; đang xử lý hộp thoại sau đăng.")
            if await _click_visible_text_button(page, ("Lúc khác", "Not now", "Maybe later"), timeout_ms=1500, required=False):
                progress(7, "Đã đóng lời nhắc bằng nút Lúc khác.")
            else:
                progress(7, "Facebook không hiện lời nhắc Lúc khác; tiếp tục xác nhận.")
            confirmation = await _wait_for_facebook_publish_confirmation(page)
            if not confirmation:
                progress(7, "Không đọc được thông báo xác nhận sau 45 giây; kiểm tra danh sách Reels.", level="warning")
                # Facebook does not always show a banner. A reel that appears in the Reels list is proof enough.
                found = await _find_new_reel_url(session, reels_url, reels_before, posted_at, progress)
                if found:
                    ctx.set_post_url(found)
                    return f'reels_list="{found}"'
                progress(7, "Không thấy Reel mới; lệnh Đăng đã được gửi nhưng chưa xác nhận được.", level="warning")
                return ""
            progress(7, "Facebook đã xác nhận đăng (%s).", confirmation)
            ctx.set_post_url(await _find_new_reel_url(session, reels_url, reels_before, posted_at, progress))
            return confirmation
        finally:
            await _close_page_quietly(reels_tab)
