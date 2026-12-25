"""TikTok uploader (async): TikTok Studio upload page -> caption -> content check -> Post.

The page is driven by text and ``data-e2e`` selectors; the new video's link comes from the answer to the call that
creates the post.
"""
from __future__ import annotations

import asyncio
import re
import time

from core.account_alerts import report_account_issue
from core.utils import logger
from profile_automation.async_browser_utils import (
    goto_with_diagnostics,
    is_captcha_present,
    set_video_file_background,
)
from profile_automation.uploaders import upload_cooldown
from profile_automation.uploaders.cover_image import apply_cover_image, cover_path_of
from profile_automation.uploaders.async_base import AsyncUploader, UploadContext
from profile_automation.uploaders.base_uploader import UploadSkipped
from profile_automation.uploaders.tiktok_cooldown import record_tiktok_upload
from services.browser import async_wait

UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload?from=webapp"
# TikTok's copyright/content check runs on its servers and has taken 7+ minutes.
# After this many seconds without a verdict the video is posted anyway.
CONTENT_CHECK_TIMEOUT_SECONDS = 120
# A CAPTCHA nobody solves (the browser may be hidden) must not hold an upload slot for ever.
CAPTCHA_TIMEOUT_SECONDS = 300
CAPTION_BOX_SELECTORS = (
    'div[class*="notranslate"][contenteditable="true"]',
    'div[data-contents="true"]',
    ".public-DraftEditor-content",
)
CLICK_UPLOAD_X, CLICK_UPLOAD_Y = 1117, 835


HASHTAG_PATTERN = re.compile(r"#\S+")
PUBLISH_SUCCESS_TEXTS = (
    "Your video is being uploaded to TikTok",
    "Upload another video",
    "Manage posts",
    "Video của bạn đang được tải lên TikTok",
    "Tải video khác lên",
    "Quản lý bài đăng",
    "Your video has been published",
    "Video đã được đăng",
    "Video has been published",
    "Post another video",
    "Đăng video khác",
    "Manage your posts",
    "Quản lý bài viết",
    "Video của bạn đang được xử lý",
    "Your video is being processed",
    "Bài viết của bạn đang được xử lý",
)

async def _close_page_quietly(page) -> None:
    if page is None:
        return
    try:
        if not page.is_closed():
            await page.close()
    except Exception:
        pass


async def _upload_page_ready(page) -> bool:
    return await page.locator('input[type="file"]').count() > 0


async def _caption_prefilled(page) -> bool:
    """TikTok puts the file name into the caption box once it has taken the video; typing before that is lost."""
    box = page.locator(", ".join(CAPTION_BOX_SELECTORS)).first
    return await box.is_visible() and bool((await box.inner_text(timeout=500)).strip())


async def _visible_confirmation_texts(page) -> frozenset[str]:
    visible = set()
    for text in PUBLISH_SUCCESS_TEXTS:
        try:
            if await page.get_by_text(text, exact=False).first.is_visible(timeout=300):
                visible.add(text)
        except Exception:
            continue
    return frozenset(visible)


async def _publish_confirmation_signal(page, ignore: frozenset[str] = frozenset()) -> str:
    for text in PUBLISH_SUCCESS_TEXTS:
        if text in ignore:
            continue
        try:
            if await page.get_by_text(text, exact=False).first.is_visible(timeout=800):
                return f'text="{text}"'
        except Exception:
            continue
    try:
        current_url = str(page.url or "")
    except Exception:
        current_url = ""
    if any(
        marker in current_url.casefold()
        for marker in (
            "/tiktokstudio/content",
            "/creator-center/content",
            "/tiktokstudio/posts",
            "/creator-center/posts",
            "/creator_center",
        )
    ) or (current_url and "/upload" not in current_url.casefold() and "tiktokstudio" in current_url.casefold()):
        return f'url="{current_url}"'

    try:
        toasts = page.locator('div[class*="toast"]:visible, div[role="alert"]:visible')
        for index in range(min(await toasts.count(), 5)):
            txt = (await toasts.nth(index).inner_text(timeout=200)).strip()
            if any(
                k in txt.casefold()
                for k in ("đã đăng", "published", "uploaded", "đang được", "processing", "thành công", "success", "quản lý", "manage")
            ):
                return f'toast="{txt[:60]}"'
    except Exception:
        pass

    try:
        modal = page.locator(
            'div[role="dialog"]:has-text("Manage"), div[role="dialog"]:has-text("Quản lý"), '
            'div[role="dialog"]:has-text("Upload"), div[role="dialog"]:has-text("Tải lên")'
        )
        if await modal.count() > 0 and await modal.first.is_visible():
            return "modal_completed"
    except Exception:
        pass

    return ""


# TikTok's feature tips ("New editing features added"), mostly on the first post after signing in.
GUIDE_BUTTON_NAME = re.compile(r"^\s*(Got it|Đã hiểu|Tôi hiểu)\s*$", re.IGNORECASE)

POST_CONFIRM_SECONDS = 45
# If the upload form is still untouched this long after clicking Post, the click was ignored.
POST_RESEND_AFTER_SECONDS = 20

EXIT_PROMPT_TEXTS = ("Are you sure you want to exit", "Bạn có chắc chắn muốn thoát", "Bạn có chắc muốn thoát")
POST_BUTTON_NAME = re.compile(r"^\s*(Post|Đăng)\s*$", re.IGNORECASE)


POST_BUTTON_E2E_SELECTOR = 'button[data-e2e="post_video_button"]'


async def _dismiss_guides(page) -> int:
    """Close any tip covering the upload form; it swallows every click until it is gone. Never waits."""
    closed = 0
    for _ in range(3):  # a tour can show one tip after another
        try:
            buttons = page.get_by_role("button", name=GUIDE_BUTTON_NAME)
            button = None
            for index in range(await buttons.count()):
                if await buttons.nth(index).is_visible():
                    button = buttons.nth(index)
                    break
            if button is None:
                break
            await button.click(timeout=3000)
            closed += 1
            await async_wait.sleep(0.3)
        except Exception as exc:  # noqa: BLE001 - a tip is optional; it must never fail the upload
            logger.debug("Không đóng được hộp hướng dẫn TikTok: %s", exc)
            break
    if closed:
        logger.info("Đã đóng %s hộp hướng dẫn của TikTok.", closed)
    return closed


async def _confirm_post_while_checking(page, timeout_seconds: float = 6) -> None:
    """Accept TikTok's "post now" prompt shown when the content check is unfinished."""
    selectors = (
        'div[role="dialog"] button:has-text("Post now")',
        'div[role="dialog"] button:has-text("Đăng ngay")',
    )
    deadline = time.monotonic() + max(0, float(timeout_seconds))
    while time.monotonic() < deadline:
        for selector in selectors:
            try:
                button = page.locator(selector).first
                if await button.is_visible(timeout=500):
                    await button.click(force=True)
                    return
            except Exception:
                continue
        await async_wait.sleep(0.5)


async def _wait_for_publish_confirmation(
    page,
    timeout_seconds: float = 45,
    ignore: frozenset[str] = frozenset(),
) -> str:
    deadline = time.monotonic() + max(0, float(timeout_seconds))
    while True:
        signal = await _publish_confirmation_signal(page, ignore)
        if signal:
            return signal
        if time.monotonic() >= deadline:
            return ""
        await async_wait.sleep(2)


async def _post_click_was_ignored(page, post_btn, ignore: frozenset[str] = frozenset()) -> bool:
    """True when TikTok still shows the same upload form with an active Post button.

    Anything that suggests the post is under way (a confirmation, a new page, a disabled or
    hidden button) returns False, so a post that is only slow is never clicked twice.
    """
    try:
        url = str(page.url or "").casefold()
    except Exception:
        url = ""
    if "/upload" not in url:
        return False
    if await _publish_confirmation_signal(page, ignore):
        return False
    try:
        return bool(await post_btn.is_visible(timeout=1000) and await post_btn.is_enabled())
    except Exception:
        return False


async def _find_post_button(page):
    """The Post button: TikTok Studio's own test id first, then a button named exactly Post/Đăng.

    Matching any button that merely contains the word also picks up the "Bài đăng"/"Posts" menu
    item and the buttons beside Post, which leaves the page ("Are you sure you want to exit?").
    """
    for locator in (
        lambda: page.locator(POST_BUTTON_E2E_SELECTOR),
        lambda: page.get_by_role("button", name=POST_BUTTON_NAME),
    ):
        try:
            found = locator()
            if int(await found.count()) > 0:
                return found.last
        except Exception as exc:  # noqa: BLE001 - try the next way of finding it
            logger.debug("Không tìm được nút Đăng: %s", exc)
    return page.locator('button:has-text("Post"), button:has-text("Đăng")').last


async def _describe_button(button) -> str:
    """What is about to be clicked, for the log: its text and where it is on the page."""
    try:
        text = " ".join(str(await button.inner_text(timeout=1500)).split())[:40]
    except Exception:
        text = "?"
    try:
        box = await button.bounding_box(timeout=1500) or {}
        where = f"x={int(box.get('x', 0))},y={int(box.get('y', 0))}"
    except Exception:
        where = "?"
    return f'"{text}" ({where})'


async def _cancel_exit_prompt(page) -> bool:
    """Close TikTok's "Are you sure you want to exit?" prompt with Cancel so the draft is kept."""
    for text in EXIT_PROMPT_TEXTS:
        try:
            dialog = page.locator(f'div[role="dialog"]:has-text("{text}")').first
            if not await dialog.is_visible(timeout=300):
                continue
            for label in ("Cancel", "Hủy"):
                button = dialog.get_by_role("button", name=label, exact=True)
                if await button.count() and await button.first.is_visible(timeout=300):
                    await button.first.click(timeout=3000)
                    return True
        except Exception:
            continue
    return False


POST_ID_KEYS = ("item_id", "itemId", "aweme_id", "post_id", "video_id", "id")


def _find_post_ids(value, depth: int = 0) -> list[str]:
    """Ids that might be the new post's, found in a JSON response (for discovery logging only)."""
    found: list[str] = []
    if depth > 5:
        return found
    if isinstance(value, dict):
        for key, item in value.items():
            if key in POST_ID_KEYS and isinstance(item, (str, int)) and len(str(item)) >= 10:
                found.append(f"{key}={item}")
            else:
                found.extend(_find_post_ids(item, depth + 1))
    elif isinstance(value, list):
        for item in value[:20]:
            found.extend(_find_post_ids(item, depth + 1))
    return found[:6]



class PostRequestLog(list):
    """The calls seen so far. Reading an answer takes a moment, so ``settle`` waits for the ones still being read."""

    def __init__(self) -> None:
        super().__init__()
        self.pending: set = set()

    async def settle(self, timeout: float = 3.0) -> None:
        pending = [task for task in self.pending if not task.done()]
        if pending:
            await asyncio.wait(pending, timeout=timeout)


def watch_post_requests(page) -> PostRequestLog:
    """Record the API calls TikTok makes after Post, with any post ids in their answers.

    The answer to the call that creates the post carries the new video's id (see ``tiktok_post_url``).
    Nothing here changes the upload.
    """
    seen = PostRequestLog()

    async def read(response) -> None:
        try:
            request = response.request
            if str(getattr(request, "resource_type", "")) not in {"xhr", "fetch"}:
                return
            if len(seen) >= 80:
                return
            path = response.url.split("?", 1)[0].replace("https://", "")[:110]
            entry = f"{request.method} {path} {response.status}"
            if request.method == "POST" and "json" in str(response.headers.get("content-type", "")).lower():
                ids = _find_post_ids(await response.json())
                if ids:
                    entry += " ids[" + ", ".join(ids) + "]"
            seen.append(entry)
        except Exception:  # noqa: BLE001 - discovery logging must never disturb the upload
            return

    def capture(response) -> None:
        task = asyncio.ensure_future(read(response))
        seen.pending.add(task)
        task.add_done_callback(seen.pending.discard)

    try:
        page.on("response", capture)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Không theo dõi được yêu cầu mạng của TikTok: %s", exc)
    return seen


POST_CREATE_PATH = "/tiktok/web/project/post/"


def tiktok_post_url(post_requests) -> str:
    """The new video's link, from the answer to the call that created the post; empty if not seen.

    TikTok serves ``/@/video/<id>`` without the account name. The ids in other answers (the list of
    posts) belong to older videos and are never used.
    """
    for entry in reversed(list(post_requests or ())):
        if POST_CREATE_PATH not in entry:
            continue
        match = re.search(r"item_id=(\d{10,})", entry)
        if match:
            return f"https://www.tiktok.com/@/video/{match.group(1)}"
    return ""


async def _click_post_and_confirm(page, post_btn, *, ignore, is_safe, progress, ctx=None) -> str:
    """Click Post and wait for TikTok to confirm; click once more if the first click was ignored.

    ``ctx`` (when given) is told right before each click, and told again if no click went through at all, so a
    post that never left is a failure and one that may have left is "unconfirmed".
    """
    sent = False

    async def click() -> None:
        nonlocal sent
        await _dismiss_guides(page)
        progress(7, "Nhấn nút Đăng: %s.", await _describe_button(post_btn))
        if ctx is not None:
            ctx.mark_submitted()
        try:
            await post_btn.click(timeout=15000)
        except Exception as exc:  # noqa: BLE001 - something covers it; the forced click ignores that check
            progress(7, "Nhấn Đăng thường không được (%s); nhấn cưỡng bức.", str(exc).splitlines()[0][:120], level="warning")
            try:
                await post_btn.click(force=True)
            except Exception:
                if ctx is not None:
                    ctx.submitted = sent
                raise
        sent = True
        if not is_safe:
            await _confirm_post_while_checking(page)

    await click()
    progress(7, "Đã nhấn Đăng; đang chờ TikTok xác nhận.")
    confirmation = await _wait_for_publish_confirmation(page, timeout_seconds=POST_RESEND_AFTER_SECONDS, ignore=ignore)
    if confirmation:
        return confirmation
    if await _cancel_exit_prompt(page):
        progress(7, "TikTok hiện hộp thoại thoát trang; đã bấm Hủy để giữ bản nháp.", level="warning")
    if not await _post_click_was_ignored(page, post_btn, ignore):
        return await _wait_for_publish_confirmation(
            page, timeout_seconds=POST_CONFIRM_SECONDS - POST_RESEND_AFTER_SECONDS, ignore=ignore
        )
    progress(
        7,
        "TikTok chưa phản hồi lần nhấn Đăng đầu (nút Đăng vẫn sáng, trang chưa đổi); nhấn lại một lần.",
        level="warning",
    )
    await click()
    return await _wait_for_publish_confirmation(page, timeout_seconds=POST_CONFIRM_SECONDS, ignore=ignore)


async def _type_caption_with_tiktok_hashtags(page, caption_text: str) -> None:
    text = caption_text or ""
    cursor = 0
    for match in HASHTAG_PATTERN.finditer(text):
        prefix = text[cursor:match.start()]
        hashtag = match.group(0)
        if prefix:
            await page.keyboard.type(prefix, delay=50)
        await page.keyboard.type(hashtag, delay=50)
        await async_wait.sleep(0.2)
        await page.keyboard.press("Space")
        await async_wait.sleep(0.2)
        await page.keyboard.press("Backspace")
        await async_wait.sleep(0.8)
        await page.keyboard.press("Tab")
        await async_wait.sleep(0.2)
        cursor = match.end()
    suffix = text[cursor:]
    if suffix:
        await page.keyboard.type(suffix, delay=50)


def _squash(value: str) -> str:
    return "".join((value or "").split())


async def _caption_is_intact(caption_box, expected: str) -> bool:
    """True when the editor holds the caption we meant to type (whitespace aside)."""
    try:
        actual = await caption_box.evaluate("element => element.innerText || element.textContent || ''")
    except Exception:
        return True  # cannot read it: do not second-guess a caption we cannot see
    return _squash(actual) == _squash(expected)


SAFE_TEXTS = (
    "Không phát hiện vấn đề nào. Tuy nhiên, video của bạn vẫn có thể bị xóa sau này",
    "No issues found. However, your video could still be removed later",
)
RESTRICTED_TEXTS = (
    "Nội dung có thể sẽ bị hạn chế. Bạn vẫn có thể đăng bài",
    "Content may be restricted. You can still post",
)


class TikTokUploader(AsyncUploader):
    platform = "tiktok"
    label = "TikTok"
    entry_url = UPLOAD_URL
    total_steps = 7

    async def prepare(self, ctx: UploadContext) -> str:
        # The gap between two posts of one account is kept before a browser is even opened.
        try:
            minutes = ctx.config.get("min_interval_minutes", 10)
            seconds = max(10.0, float(minutes) * 60.0)
        except (TypeError, ValueError):
            seconds = 600.0
        await upload_cooldown.await_cooldown(
            "tiktok", ctx.profile_id, seconds, cancel_event=ctx.profile.get("_runtime_cancel_event")
        )
        return ctx.video_path

    async def publish(self, ctx: UploadContext, upload_path: str) -> str:
        page = ctx.page
        progress = ctx.progress
        progress(3, "Đang mở TikTok Studio.")
        page = ctx.page = await goto_with_diagnostics(
            page, UPLOAD_URL, wait_until="domcontentloaded", timeout_ms=60000, label="TikTok", profile=ctx.profile
        )
        await async_wait.wait_until(lambda: _upload_page_ready(page), 5)
        await async_wait.sleep(1)
        progress(3, "TikTok Studio đã tải xong.")

        progress(4, "Đang kiểm tra CAPTCHA.")
        if await is_captcha_present(page):
            report_account_issue(ctx.profile_id, "tiktok", "publish", "TikTok đang yêu cầu xác minh CAPTCHA.", kind="captcha")
            progress(4, "Phát hiện CAPTCHA; đang chờ người dùng xử lý.", level="warning")
            waited = 0
            while await is_captcha_present(page):
                if waited >= CAPTCHA_TIMEOUT_SECONDS:
                    raise RuntimeError(
                        f"TikTok yêu cầu xác minh CAPTCHA quá {CAPTCHA_TIMEOUT_SECONDS // 60} phút chưa được xử lý. "
                        "Mở trình duyệt của hồ sơ, giải CAPTCHA rồi bấm Thử lại."
                    )
                await async_wait.sleep(5)
                waited += 5
                if waited % 30 == 0:
                    progress(4, "Vẫn đang chờ xử lý CAPTCHA (%s giây).", waited)
            progress(4, "CAPTCHA đã được xử lý; tiếp tục đăng.")
        else:
            progress(4, "Không phát hiện CAPTCHA.")

        try:
            client = await page.context.new_cdp_session(page)
            await client.send("Browser.setDownloadBehavior", {"behavior": "default"})
        except Exception as exc:
            progress(5, "Không thiết lập được chế độ tải tệp: %s", exc, level="warning")

        async def trigger_file_chooser():
            for selector in (
                'div.Button__content:has-text("Select video")',
                'button:has-text("Select video")',
                'text="Select video"',
            ):
                try:
                    button = page.locator(selector).first
                    if await button.is_visible(timeout=3000):
                        await button.click(force=True)
                        return
                except Exception:
                    continue
            await page.mouse.click(CLICK_UPLOAD_X, CLICK_UPLOAD_Y)

        progress(5, "Đang đưa tệp video vào TikTok Studio.")
        await set_video_file_background(page, upload_path, trigger_file_chooser)
        progress(5, "TikTok Studio đã nhận tệp; chờ giao diện xử lý video.")
        await async_wait.wait_until(lambda: _caption_prefilled(page), 10, step=0.5)
        await async_wait.sleep(1)

        caption_box = None
        caption_selector = ""
        for selector in CAPTION_BOX_SELECTORS:
            try:
                caption_box = await page.wait_for_selector(selector, timeout=5000)
                if caption_box:
                    caption_selector = selector
                    break
            except Exception:
                continue

        if caption_box:
            await _dismiss_guides(page)
            await caption_box.click()
            await async_wait.sleep(0.3)
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await async_wait.sleep(0.3)
            use_original = bool(
                ctx.profile.get("_runtime_use_original_desc", False) or ctx.config.get("use_original_desc", False)
            )
            text = ctx.caption()
            await _type_caption_with_tiktok_hashtags(page, text)
            if not await _caption_is_intact(caption_box, text):
                # Typing key by key can scramble when the tab is not in front (several platforms share one
                # browser): wipe it and put the text in as a single input instead of posting a mangled caption.
                progress(6, "Mô tả TikTok bị lệch khi gõ; nhập lại.", level="warning")
                await caption_box.click()
                await page.keyboard.press("Control+A")
                await page.keyboard.press("Backspace")
                await async_wait.sleep(0.3)
                await page.keyboard.insert_text(text)
                await async_wait.sleep(0.5)
            await page.mouse.click(10, 10)
            await async_wait.sleep(1)
            progress(
                6, "Đã nhập mô tả (%s ký tự, nguồn=%s, ô nhập=%s).",
                len(text), "mô tả gốc" if use_original else "mô tả cấu hình", caption_selector,
            )
        else:
            progress(6, "Không tìm thấy ô mô tả; giữ nguyên nội dung trên giao diện.", level="warning")

        await _dismiss_guides(page)
        await apply_cover_image(
            page,
            cover_path_of(ctx.profile),
            platform="TikTok",
            progress=progress,
            step=6,
            open_pattern=r"Edit cover|Chỉnh sửa ảnh bìa|Sửa ảnh bìa|Chọn ảnh bìa|编辑封面|选择封面",
            tab_pattern=r"Upload cover|Tải ảnh bìa lên|Tải lên ảnh bìa|上传封面",
            confirm_pattern=r"^\s*(Confirm|Save|Xác nhận|Lưu|确认|保存)\s*$",
        )
        await _dismiss_guides(page)
        skip_checks = bool(ctx.config.get("skip_checks", False))
        is_safe = False
        restricted = False
        if skip_checks:
            progress(6, "Hồ sơ chọn đăng luôn: không đợi TikTok kiểm tra nội dung/bản quyền.")
        else:
            progress(6, "Đang chờ TikTok kiểm tra nội dung/bản quyền.")
            await page.mouse.click(475, 579)
            await async_wait.sleep(1)
            await page.keyboard.press("End")
            await async_wait.sleep(3)
            safe_el = page.get_by_text(SAFE_TEXTS[0]).or_(page.get_by_text(SAFE_TEXTS[1])).first
            fail_el = page.get_by_text(RESTRICTED_TEXTS[0]).or_(page.get_by_text(RESTRICTED_TEXTS[1])).first
            for waited in range(CONTENT_CHECK_TIMEOUT_SECONDS):
                await _dismiss_guides(page)
                if await safe_el.is_visible():
                    is_safe = True
                    progress(6, "TikTok xác nhận không phát hiện vấn đề nội dung.")
                    break
                if await fail_el.is_visible():
                    restricted = True
                    progress(6, "TikTok cảnh báo nội dung có thể bị hạn chế.", level="warning")
                    break
                if waited % 30 == 0:
                    progress(6, "Vẫn đang chờ kiểm tra nội dung (%s/%s giây).", waited, CONTENT_CHECK_TIMEOUT_SECONDS)
                await async_wait.sleep(1)

        if restricted:
            raise UploadSkipped("TikTok báo nội dung có thể bị hạn chế; đã bỏ qua video.")
        if not is_safe and not skip_checks:
            progress(
                6, "TikTok chưa trả kết quả kiểm tra sau %s giây; đăng luôn.", CONTENT_CHECK_TIMEOUT_SECONDS, level="warning"
            )

        progress(7, "Đang tìm và chờ nút Đăng sẵn sàng.")
        await _dismiss_guides(page)
        post_btn = await _find_post_button(page)
        try:
            await post_btn.scroll_into_view_if_needed()
        except Exception as exc:
            progress(7, "Không cuộn được đến nút Đăng: %s", exc, level="warning")

        waited = 0
        while waited < 300 and not await post_btn.is_enabled():
            await async_wait.sleep(2)
            waited += 2
            if waited % 30 == 0:
                progress(7, "Nút Đăng chưa sẵn sàng (%s/300 giây).", waited)
        if not await post_btn.is_enabled():
            raise RuntimeError("Nút Đăng không sẵn sàng sau 300 giây.")

        already_visible = await _visible_confirmation_texts(page)
        post_requests = watch_post_requests(page)
        try:
            confirmation = await _click_post_and_confirm(
                page, post_btn, ignore=already_visible, is_safe=is_safe, progress=progress, ctx=ctx
            )
        finally:
            if ctx.submitted:
                await asyncio.to_thread(record_tiktok_upload, ctx.profile_id)  # the gap counts from the click
        if not confirmation:
            return ""
        progress(7, "TikTok đã xác nhận yêu cầu đăng (%s).", confirmation)
        await post_requests.settle()
        progress(7, "Yêu cầu mạng sau khi nhấn Đăng: %s", " | ".join(post_requests[-25:]) or "(không có)")
        post_url = tiktok_post_url(post_requests)
        if post_url:
            ctx.set_post_url(post_url)
            progress(7, "Link video TikTok: %s", post_url)
        else:
            progress(7, "Không đọc được link video TikTok.", level="warning")
        return confirmation
