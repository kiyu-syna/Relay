"""Instagram uploader: shares the video as a Reel from the account's own browser profile.

Instagram's web UI has no ``data-testid``; buttons are found by role and visible name. Every name is matched in
English, Vietnamese and Chinese because the account's interface language decides the text.
The Reel's address is read from Instagram's configure response or confirmation UI.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from core.utils import logger
from profile_automation.async_browser_utils import goto_with_diagnostics, set_media_files_background
from profile_automation.uploaders.cover_image import apply_cover_image, cover_path_of
from profile_automation.uploaders.async_base import (
    AsyncUploader,
    UploadContext,
    UploadWatch,
    upload_budget,
)
from profile_automation.uploaders.base_uploader import UploadLimitReached, UploadSkipped
from profile_automation.uploaders.photo_post import images_of, validate_photos
from profile_automation.uploaders.text_limits import build_instagram_caption
from services.browser import async_wait

HOME_URL = "https://www.instagram.com/"
REEL_URL = "https://www.instagram.com/reel/{}/"
PHOTO_URL = "https://www.instagram.com/p/{}/"
CROP_LABEL_RE = re.compile(r"^(Select crop|Chọn kích thước cắt|Chọn cắt|选择裁剪|選擇裁剪)$", re.I)
ORIGINAL_RE = re.compile(r"^\s*(Original|Gốc|Bản gốc|原图|原始|原始比例)\s*$", re.I)
POST_PATH_RE = re.compile(r"^/(reel|p)/([A-Za-z0-9_-]+)/?$")

NEXT_RE = re.compile(r"^\s*(Next|Tiếp|Tiếp theo|下一步|下一個|下一个)\s*$", re.I)
SHARE_RE = re.compile(r"^\s*(Share|Chia sẻ|分享)\s*$", re.I)
OK_RE = re.compile(r"^\s*(OK|Got it|Đã hiểu|知道了|好|确定|確定)\s*$", re.I)
NOT_NOW_RE = re.compile(r"^\s*(Not now|Lúc khác|Để sau|以后再说|以後再說|稍后|暂不|暫不)\s*$", re.I)
# Instagram has called the sidebar "create" icon New post / Create, and (2026 layout) just "Post" ("Bài viết" in Vietnamese).
CREATE_LABEL_RE = re.compile(r"^(New post|Create|Post|Tạo|Bài viết mới|Đăng bài|新帖子|创建|建立|新貼文|Bài viết|Crear|Criar|Créer|Erstellen|Buat|作成|만들기)$", re.I)
POST_ITEM_RE = re.compile(r"^\s*(Post|Bài viết|帖子|貼文|发布)\s*$", re.I)
SELECT_RE = re.compile(r"(Select from computer|Chọn từ máy tính|从电脑中选择|從電腦選擇)", re.I)
CAPTION_LABEL_RE = re.compile(r"(Write a caption|Viết chú thích|输入说明文字|撰写说明|撰寫說明)", re.I)
SUCCESS_RE = re.compile(
    r"(Your (post|reel) has been shared|Reel shared|Post shared|Đã chia sẻ|đã được chia sẻ|已分享|已分享你的)", re.I
)
FAILED_RE = re.compile(
    r"(Couldn.t share|Something went wrong|Không thể chia sẻ|Đã xảy ra lỗi|无法分享|分享失败|出错了)", re.I
)
LIMIT_RE = re.compile(r"(limit|giới hạn|限制)", re.I)

COVER_INPUT = 'div[role="dialog"] input[type="file"][accept="image/jpeg,image/png"]'

VIDEO_EXTS = frozenset({".mp4", ".mov", ".m4v"})
MAX_VIDEO_BYTES = 4 * 1024 * 1024 * 1024  # Reels accept very large files; the practical cap is the 15-minute length
DEFAULT_MAX_REEL_SECONDS = 15 * 60
MIN_REEL_SECONDS = 3
CONFIRM_SECONDS = 120
POST_URL_GRACE_SECONDS = 5


def instagram_page_problem(url: str) -> str:
    low = str(url or "").lower()
    if "/accounts/login" in low or "/accounts/emailsignup" in low:
        return "Instagram chưa đăng nhập hoặc phiên đã hết hạn. Mở trình duyệt của hồ sơ và đăng nhập, rồi thử lại."
    if "/challenge" in low or "/accounts/suspended" in low or "/accounts/disabled" in low:
        return "Instagram yêu cầu xác minh hoặc tài khoản bị hạn chế (/challenge). Hãy xử lý trong trình duyệt của hồ sơ."
    return ""


def instagram_json(text: str) -> Any:
    """Instagram's web answers: JSON, sometimes behind ``for (;;);`` and wrapped in ``payload``. None if neither."""
    try:
        data = json.loads(str(text or "").strip().removeprefix("for (;;);"))
    except ValueError:
        return None
    return data["payload"] if isinstance(data, dict) and isinstance(data.get("payload"), dict) else data


def reel_code_from_configure(payload: Any) -> tuple[str, str]:
    """``(shortcode, error)`` from a ``media/configure`` answer."""
    if not isinstance(payload, dict):
        return "", ""
    if str(payload.get("status") or "").lower() == "fail":
        return "", str(payload.get("message") or "configure_failed")
    media = payload.get("media") if isinstance(payload.get("media"), dict) else {}
    code = str(media.get("code") or media.get("shortcode") or payload.get("shortcode") or "")
    return (code if re.fullmatch(r"[A-Za-z0-9_-]+", code) else ""), ""


def instagram_post_url(value: str) -> str:
    try:
        url = urlsplit(urljoin(HOME_URL, value))
    except ValueError:
        return ""
    match = POST_PATH_RE.fullmatch(url.path)
    if url.scheme != "https" or url.netloc not in {"instagram.com", "www.instagram.com"} or not match:
        return ""
    return f"{HOME_URL}{match[1]}/{match[2]}/"


class InstagramUploader(AsyncUploader):
    platform = "instagram"
    label = "Instagram"
    entry_url = HOME_URL
    total_steps = 7

    def validate(self, ctx: UploadContext) -> None:
        if images_of(ctx.profile):
            validate_photos(images_of(ctx.profile))
            return
        path = Path(ctx.video_path)
        if path.suffix.lower() not in VIDEO_EXTS:
            raise UploadSkipped(f"Instagram Reels chỉ nhận video MP4/MOV, không nhận {path.suffix or 'tệp không có đuôi'}.")
        if path.stat().st_size > MAX_VIDEO_BYTES:
            raise UploadSkipped("Video vượt giới hạn dung lượng của Instagram.")
        duration = float(ctx.video.duration_seconds or 0)
        limit = int(ctx.config.get("max_video_seconds") or DEFAULT_MAX_REEL_SECONDS)
        if duration and duration < MIN_REEL_SECONDS:
            raise UploadSkipped(f"Video chỉ dài {duration:.1f} giây, ngắn hơn mức tối thiểu {MIN_REEL_SECONDS} giây của Reels.")
        if duration and duration > limit:
            raise UploadSkipped(f"Video dài {duration:.0f} giây, vượt giới hạn {limit} giây của Reels.")

    async def publish(self, ctx: UploadContext, upload_path: str) -> str:
        page = ctx.page
        caption = build_instagram_caption(ctx.caption())
        state: dict[str, Any] = {"code": "", "error": "", "request_sent": False}

        def on_request(request) -> None:
            if ctx.submitted and "/api/v1/media/configure" in str(request.url or ""):
                state["request_sent"] = True

        async def on_response(response) -> None:
            if not ctx.submitted or "/api/v1/media/configure" not in str(response.url or ""):
                return
            try:
                payload = instagram_json(await response.text())
            except Exception:
                payload = None
            code, error = reel_code_from_configure(payload)
            if error:
                state["error"] = error
            elif code:
                state["code"] = code
            elif response.status >= 400:
                state["error"] = f"HTTP {response.status}"

        page.on("request", on_request)
        page.on("response", on_response)

        ctx.progress(3, "Đang mở Instagram.")
        page = ctx.page = await goto_with_diagnostics(
            page, HOME_URL, wait_until="domcontentloaded", timeout_ms=60000, label="Instagram", profile=ctx.profile
        )
        await self._open_create_dialog(ctx)

        images = images_of(ctx.profile)
        ctx.progress(4, "Đang đưa %s vào hộp thoại tạo bài.", f"{len(images)} ảnh" if images else "video")
        dialog = page.locator('div[role="dialog"]').last
        select_button = dialog.get_by_role("button", name=SELECT_RE)
        await set_media_files_background(
            page, images or upload_path, trigger_file_chooser=None if not await select_button.count() else (
                lambda: select_button.first.click(timeout=8000)
            )
        )
        await async_wait.sleep(2.0)
        if images:
            await self._keep_photo_ratio(ctx)

        ctx.progress(5, "Đang qua các bước cắt khung và chỉnh sửa.")
        await self._advance_to_caption(ctx)

        ctx.progress(6, "Đang nhập chú thích (%s ký tự).", len(caption))
        if caption:
            await self._type_caption(ctx, caption)

        share = await self._visible_button(page, SHARE_RE, timeout=20)
        if share is None:
            raise RuntimeError("Không thấy nút Chia sẻ (Share) của Instagram.")
        ctx.progress(7, "Đang bấm Chia sẻ và chờ Instagram đăng %s.", "bài ảnh" if images_of(ctx.profile) else "Reel")
        await async_wait.sleep(1.0)
        ctx.mark_submitted()
        try:
            await share.click(timeout=8000)
        except Exception:
            if not state["request_sent"]:
                ctx.submitted = False
                raise
        return await self._confirm(ctx, state, os.path.getsize(upload_path))

    # ── steps ─────────────────────────────────────────────────────────────────────────────────────
    async def _dismiss_popups(self, page) -> None:
        for pattern in (NOT_NOW_RE, OK_RE):
            for role in ("button",):
                button = page.get_by_role(role, name=pattern).first
                try:
                    if await button.count() and await button.is_visible():
                        await button.click(timeout=2000)
                        await async_wait.sleep(0.5)
                except Exception:
                    pass

    async def _visible_button(self, page, pattern: re.Pattern, *, timeout: float):
        deadline = asyncio.get_running_loop().time() + timeout
        scope = page.locator('div[role="dialog"]')
        while asyncio.get_running_loop().time() < deadline:
            button = scope.get_by_role("button", name=pattern).first
            try:
                if await button.count() and await button.is_visible():
                    return button
            except Exception:
                pass
            await async_wait.sleep(0.5)
        return None

    async def _open_create_dialog(self, ctx: UploadContext) -> None:
        page = ctx.page
        deadline = asyncio.get_running_loop().time() + 40
        clicked = False
        while asyncio.get_running_loop().time() < deadline and not clicked:
            problem = instagram_page_problem(page.url)
            if problem:
                raise RuntimeError(problem)
            await self._dismiss_popups(page)
            icons = page.locator("svg[aria-label]")
            for index in range(min(await icons.count(), 40)):
                icon = icons.nth(index)
                try:
                    label = (await icon.get_attribute("aria-label")) or ""
                    if not CREATE_LABEL_RE.match(label.strip()) or not await icon.is_visible():
                        continue
                    target = icon.locator("xpath=ancestor::*[self::a or self::button or @role='button' or @role='link'][1]")
                    await (target if await target.count() else icon).first.click(timeout=4000)
                    clicked = True
                    break
                except Exception:
                    continue
            if not clicked:
                await async_wait.sleep(0.8)
        if not clicked:
            raise RuntimeError("Không tìm thấy nút Tạo (Create) trên Instagram; có thể giao diện đã đổi hoặc chưa đăng nhập.")
        await async_wait.sleep(1.0)
        # The Create button opens a small menu (Post / Live ad...) on some layouts; pick "Post".
        if not await page.locator('div[role="dialog"] input[type="file"]').count():
            item = page.get_by_role("link", name=POST_ITEM_RE).first
            if not await item.count():
                item = page.get_by_role("menuitem", name=POST_ITEM_RE).first
            try:
                if await item.count() and await item.is_visible():
                    await item.click(timeout=4000)
                    await async_wait.sleep(1.0)
            except Exception:
                pass
        await page.locator('div[role="dialog"]').last.wait_for(state="visible", timeout=15000)

    async def _keep_photo_ratio(self, ctx: UploadContext) -> None:
        """Instagram crops to a square unless "Original" is chosen. Best effort: the post still goes out."""
        dialog = ctx.page.locator('div[role="dialog"]').last
        try:
            await dialog.locator("svg[aria-label]").and_(ctx.page.get_by_label(CROP_LABEL_RE)).first.click(timeout=4000)
            await dialog.get_by_text(ORIGINAL_RE).first.click(timeout=4000)
        except Exception:
            ctx.progress(4, "Không chọn được tỉ lệ gốc; Instagram có thể cắt ảnh thành hình vuông.", level="warning")

    async def _advance_to_caption(self, ctx: UploadContext) -> None:
        """Click Next through the crop and edit steps until the caption step (the one with Share)."""
        page = ctx.page
        watch = UploadWatch(page, hard_cap_seconds=upload_budget(os.path.getsize(ctx.video_path)))
        cover = "" if images_of(ctx.profile) else cover_path_of(ctx.profile)
        try:
            for _ in range(5):
                # A one-time notice ("Video posts are now shared as reels") must be confirmed first.
                ok = page.locator('div[role="dialog"]').get_by_role("button", name=OK_RE).first
                try:
                    if await ok.count() and await ok.is_visible():
                        await ok.click(timeout=3000)
                        await async_wait.sleep(0.8)
                except Exception:
                    pass
                if await self._visible_button(page, SHARE_RE, timeout=1.5) is not None:
                    return
                nxt = await self._visible_button(page, NEXT_RE, timeout=45)
                if nxt is None:
                    reason = watch.reason()
                    raise RuntimeError(
                        "Instagram không cho chuyển bước (nút Tiếp không xuất hiện)"
                        + (f"; video có thể bị từ chối hoặc xử lý quá lâu ({reason})." if reason else ".")
                    )
                # The cover picker lives on the edit step ("Cover photo"), one step before the caption.
                if cover and await page.locator(COVER_INPUT).count():
                    await apply_cover_image(
                        page, cover, platform="Instagram", progress=ctx.progress, step=5, input_selector=COVER_INPUT
                    )
                    cover = ""
                await nxt.click(timeout=6000)
                await async_wait.sleep(1.5)
            if await self._visible_button(page, SHARE_RE, timeout=10) is None:
                raise RuntimeError("Không tới được bước nhập chú thích của Instagram sau 5 lần bấm Tiếp.")
        finally:
            if cover:
                ctx.progress(5, "Không tìm thấy chỗ đặt ảnh bìa trên Instagram; dùng ảnh bìa mặc định.", level="warning")
            watch.detach()

    async def _type_caption(self, ctx: UploadContext, caption: str) -> None:
        page = ctx.page
        dialog = page.locator('div[role="dialog"]').last
        box = dialog.get_by_role("textbox", name=CAPTION_LABEL_RE).first
        if not await box.count():
            box = dialog.locator('div[contenteditable="true"][role="textbox"], textarea').first
        await box.wait_for(state="visible", timeout=15000)
        await box.click()
        await page.keyboard.insert_text(caption + " ")
        await async_wait.sleep(0.6)
        popup = page.locator('div[role="listbox"]').first
        try:
            if await popup.count() and await popup.is_visible():
                await page.keyboard.press("Escape")  # closes the hashtag list; the dialog stays open
        except Exception:
            pass

    async def _confirm(self, ctx: UploadContext, state: dict, size: int) -> str:
        page = ctx.page
        # The file was sent before "Share"; what remains is Instagram finishing the Reel, which takes longer for big files.
        finish_seconds = CONFIRM_SECONDS + min(600.0, size / (1024 * 1024) * 2.0)
        watch = UploadWatch(page, hard_cap_seconds=finish_seconds, stall_seconds=min(finish_seconds, 120.0))
        loop = asyncio.get_running_loop()
        link_deadline = None
        try:
            while True:
                if state["error"]:
                    ctx.submitted = False  # Instagram answered with an error: nothing was posted
                    message = state["error"]
                    if LIMIT_RE.search(message):
                        raise UploadLimitReached(f"Instagram từ chối vì giới hạn: {message}")
                    raise RuntimeError(f"Instagram từ chối đăng bài: {message}")
                if state["code"]:
                    url = (PHOTO_URL if images_of(ctx.profile) else REEL_URL).format(state["code"])
                    ctx.set_post_url(url)
                    ctx.progress(7, "Instagram đã xác nhận bài đăng: %s", url)
                    await async_wait.sleep(3.0)
                    return f"configure {state['code']}"
                dialogs = await page.evaluate(
                    """() => Array.from(document.querySelectorAll('div[role="dialog"]'))
                        .filter(dialog => dialog.getClientRects().length)
                        .map(dialog => ({
                            text: dialog.innerText,
                            links: Array.from(dialog.querySelectorAll('a[href]'), link => link.href)
                        }))"""
                )
                success = next((dialog for dialog in dialogs if SUCCESS_RE.search(dialog["text"])), None)
                if success is not None:
                    for candidate in [page.url, *success["links"]]:
                        if url := instagram_post_url(candidate):
                            ctx.set_post_url(url)
                            ctx.progress(7, "Instagram đã xác nhận bài đăng: %s", url)
                            return "dialog link"
                    if link_deadline is None:
                        link_deadline = loop.time() + POST_URL_GRACE_SECONDS
                text = "\n".join(dialog["text"] for dialog in dialogs)
                if FAILED_RE.search(text):
                    ctx.submitted = False
                    raise RuntimeError("Instagram báo không thể chia sẻ bài.")
                if "sharing" in text.lower() or "đang chia sẻ" in text.lower():
                    watch.pulse("sharing")
                if link_deadline is not None:
                    if loop.time() >= link_deadline:
                        return "dialog"
                    await async_wait.sleep(0.25)
                    continue
                reason = watch.reason()
                if reason:
                    return ""  # sent, never confirmed: the base class reports it as unconfirmed
                await async_wait.sleep(1.0)
        finally:
            watch.detach()
