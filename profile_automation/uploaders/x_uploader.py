"""X (Twitter) uploader: posts the video with its caption from the account's own browser profile.

Selectors use X's ``data-testid`` attributes, which do not change with the account's interface language.
The post id is read from X's own ``CreateTweet`` response, not guessed from the profile page.
"""
from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Any

from playwright.async_api import Error as PlaywrightError

from core.utils import logger
from profile_automation.async_browser_utils import goto_with_diagnostics, set_media_files_background
from profile_automation.uploaders.async_base import (
    AsyncUploader,
    UploadContext,
    UploadWatch,
    upload_budget,
)
from profile_automation.uploaders.base_uploader import UploadLimitReached, UploadSkipped
from profile_automation.uploaders.text_limits import (
    X_PREMIUM_LIMIT,
    X_TWEET_LIMIT,
    build_x_text,
    x_weighted_length,
)
from services.browser import async_wait
from services.runtime.workload_coordinator import WorkloadCancelled

HOME_URL = "https://x.com/home"
COMPOSE_URL = "https://x.com/compose/post"
STATUS_URL = "https://x.com/i/status/{}"

NEW_POST_BUTTON = '[data-testid="SideNav_NewTweet_Button"]'
TEXTBOX = '[data-testid="tweetTextarea_0"]'
SUBMIT_BUTTONS = ('[data-testid="tweetButton"]', '[data-testid="tweetButtonInline"]')
TYPEAHEAD = '[data-testid="typeaheadDropdown"], div[role="listbox"][id*="typeahead"]'
ATTACHMENTS = '[data-testid="attachments"]'
SIGNED_IN_MARKERS = (
    '[data-testid="SideNav_AccountSwitcher_Button"]',
    '[data-testid="AppTabBar_Home_Link"]',
    NEW_POST_BUTTON,
)

CREATE_HINTS = ("/CreateTweet", "/CreateNoteTweet")
VIDEO_EXTS = frozenset({".mp4", ".mov", ".m4v"})
MAX_VIDEO_BYTES = 512 * 1024 * 1024
CHALLENGE_MESSAGE = "X yêu cầu xác minh bảo mật (CAPTCHA). Mở đăng nhập X của hồ sơ, hoàn tất xác minh rồi thử lại."
ACCESS_MESSAGE = (
    "X đang yêu cầu xác minh bạn là người (quét mã QR bằng điện thoại). "
    "Mở trình duyệt của hồ sơ, tự hoàn tất bước này rồi thử lại."
)
DEFAULT_MAX_VIDEO_SECONDS = 140  # a standard account; X Premium accounts can set a longer limit
CONFIRM_SECONDS = 60
COMPOSER_TRIES = 3
COVERED_SECONDS = 10

# X's own notices about the account. Only read in toasts, alerts and banners, never in the posts of the timeline.
NOTICE_NODES = '[data-testid="toast"], [data-testid="inlinePrompt"], [role="alert"], [data-testid="empty_state_header_text"]'
ACCOUNT_NOTICE_RE = re.compile(
    r"account (is|has been) (temporarily |permanently )?(suspended|locked|restricted|limited)|inauthentic behaviou?r"
    r"|might be automated|read-only mode|not allowed to perform this action"
    r"|tài khoản (của bạn )?(đã |đang )?(tạm thời )?bị (tạm )?(khóa|khoá|đình chỉ|hạn chế|giới hạn)|có vẻ (như )?(là )?tự động"
    r"|chế độ chỉ đọc",
    re.I,
)

# X error codes (``errors[0].code`` of CreateTweet)
CODE_DAILY_LIMIT = 344
CODE_DUPLICATE = 187
CODE_AUTOMATED = 226
CODE_LOCKED = (64, 326)


def same_words(shown: str, wanted: str) -> bool:
    """Whether the box holds the caption: letters and digits only, as X redraws spaces, emoji and line breaks."""
    def words(text: str) -> str:
        return "".join(re.findall(r"\w+", str(text or "")))

    return words(shown) == words(wanted)


class XPostRejected(RuntimeError):
    """X answered the post request with an error."""


def x_page_problem(url: str) -> str:
    """A message when ``url`` shows the account is signed out, locked or suspended; "" when fine."""
    low = str(url or "").lower()
    if "/i/flow/login" in low or low.rstrip("/").endswith("/login") or "/login?" in low:
        return "X chưa đăng nhập hoặc phiên đã hết hạn. Mở trình duyệt của hồ sơ và đăng nhập X, rồi thử lại."
    if "/account/access" in low:
        return ACCESS_MESSAGE
    if "/i/flow/consent_flow" in low:
        return CHALLENGE_MESSAGE
    if "/account/suspended" in low or "/suspended" in low:
        return "Tài khoản X đang bị đình chỉ."
    return ""


def classify_create_error(status: int, payload: Any) -> Exception | None:
    """Turn an error answer of CreateTweet into the exception the pipeline understands."""
    errors = []
    if isinstance(payload, dict):
        errors = [item for item in (payload.get("errors") or []) if isinstance(item, dict)]
    if not errors and status < 400:
        return None
    first = errors[0] if errors else {}
    code = first.get("code")
    message = str(first.get("message") or f"HTTP {status}")
    if code == CODE_DAILY_LIMIT:
        return UploadLimitReached(f"X báo đã đạt giới hạn đăng trong ngày: {message}")
    if code in CODE_LOCKED:
        return XPostRejected(f"Tài khoản X bị khóa hoặc bị giới hạn ({message}). Hãy kiểm tra trong trình duyệt của hồ sơ.")
    if code == CODE_AUTOMATED:
        return XPostRejected(f"X nghi ngờ hành vi tự động và từ chối đăng ({message}).")
    if code == CODE_DUPLICATE:
        return XPostRejected(f"X từ chối vì nội dung trùng với bài đã đăng ({message}).")
    return XPostRejected(f"X từ chối bài đăng: {message}")


def post_id_from_create_payload(payload: Any) -> tuple[str, str]:
    """``(rest_id, screen_name)`` of the tweet X says it created; "" for what is missing."""
    if not isinstance(payload, dict):
        return "", ""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    for key in ("create_tweet", "notetweet_create"):
        node = data.get(key)
        if not isinstance(node, dict):
            continue
        result = (node.get("tweet_results") or {}).get("result")
        if not isinstance(result, dict):
            continue
        result = result.get("tweet") if isinstance(result.get("tweet"), dict) else result
        rest_id = str(result.get("rest_id") or "")
        core = ((result.get("core") or {}).get("user_results") or {}).get("result") or {}
        name = str(
            ((core.get("core") or {}).get("screen_name"))
            or ((core.get("legacy") or {}).get("screen_name"))
            or ""
        )
        if rest_id:
            return rest_id, name
    return "", ""


class XUploader(AsyncUploader):
    platform = "x"
    label = "X"
    entry_url = HOME_URL
    total_steps = 6

    def validate(self, ctx: UploadContext) -> None:
        path = Path(ctx.video_path)
        if path.suffix.lower() not in VIDEO_EXTS:
            raise UploadSkipped(f"X chỉ nhận video MP4/MOV, không nhận {path.suffix or 'tệp không có đuôi'}.")
        size = path.stat().st_size
        if size > MAX_VIDEO_BYTES:
            raise UploadSkipped(f"Video {size / 1024 / 1024:.0f} MB vượt giới hạn 512 MB của X.")
        limit = int(ctx.config.get("max_video_seconds") or DEFAULT_MAX_VIDEO_SECONDS)
        duration = float(ctx.video.duration_seconds or 0)
        if duration and duration > limit:
            raise UploadSkipped(
                f"Video dài {duration:.0f} giây, vượt giới hạn {limit} giây của tài khoản X "
                "(tài khoản Premium có thể tăng giới hạn này trong cấu hình hồ sơ)."
            )

    async def publish(self, ctx: UploadContext, upload_path: str) -> str:
        try:
            return await self._publish(ctx, upload_path)
        except Exception:
            # Navigation to a challenge can remove the composer during any awaited action.
            try:
                await self._check_access(ctx.page)
            except XPostRejected:
                raise
            except Exception:
                pass  # A closed page must not replace the original failure.
            raise

    async def _check_access(self, page) -> None:
        problem = x_page_problem(page.url)
        if problem:
            raise XPostRejected(problem)
        challenge = await page.evaluate("""() => {
            const visible = el => !!(el && el.getClientRects().length);
            const nodes = document.querySelectorAll('iframe[src*="challenges.cloudflare.com"], iframe[src*="arkoselabs"], iframe[src*="funcaptcha"], #challenge-running, #challenge-stage, #arkoseFrame');
            return [...nodes].some(visible) || /thực hiện xác minh bảo mật|xác minh bạn là con người|verify you are human|authenticate your account/i.test(document.body?.innerText || '');
        }""")
        if challenge:
            raise XPostRejected(CHALLENGE_MESSAGE)
        notices = await page.evaluate(
            "selector => [...document.querySelectorAll(selector)].filter(el => el.getClientRects().length)"
            ".map(el => (el.innerText || '').trim().slice(0, 240)).filter(Boolean)",
            NOTICE_NODES,
        )
        for notice in notices:
            if ACCOUNT_NOTICE_RE.search(notice):
                shown = " ".join(notice.split())[:160]
                raise XPostRejected(
                    f"Tài khoản X bị khóa hoặc bị hạn chế, X báo: “{shown}”. Hãy mở trình duyệt của hồ sơ để xử lý."
                )

    async def _publish(self, ctx: UploadContext, upload_path: str) -> str:
        page = ctx.page
        long_text = bool(ctx.config.get("long_text", False))
        text = build_x_text(ctx.caption(), limit=X_PREMIUM_LIMIT if long_text else X_TWEET_LIMIT)
        state: dict[str, Any] = {"post": "", "name": "", "error": None, "upload_error": "", "request_sent": False}

        def on_request(request) -> None:
            if any(hint in str(request.url or "") for hint in CREATE_HINTS):
                state["request_sent"] = True

        async def on_response(response) -> None:
            url = str(response.url or "")
            if "/media/upload" in url:
                if response.status >= 400:
                    state["upload_error"] = f"X từ chối tệp video (HTTP {response.status})."
                return
            if not any(hint in url for hint in CREATE_HINTS):
                return
            try:
                payload = await response.json()
            except Exception:
                payload = None
            error = classify_create_error(response.status, payload)
            if error is not None:
                state["error"] = error
                return
            rest_id, name = post_id_from_create_payload(payload)
            if rest_id:
                state["post"], state["name"] = rest_id, name

        page.on("request", on_request)
        page.on("response", on_response)

        ctx.progress(3, "Đang mở X và trình soạn bài.")
        page = ctx.page = await goto_with_diagnostics(
            page, HOME_URL, wait_until="domcontentloaded", timeout_ms=60000, label="X", profile=ctx.profile
        )
        await self._wait_signed_in(ctx)
        await self._open_composer(ctx)
        await self._check_access(page)
        await page.locator(TEXTBOX).first.wait_for(state="visible", timeout=20000)

        ctx.progress(4, "Đang nhập nội dung bài (%s/%s).", x_weighted_length(text), X_PREMIUM_LIMIT if long_text else X_TWEET_LIMIT)
        if text:
            await self._write_text(ctx, text)

        ctx.progress(5, "Đang đưa video lên X.")
        await self._check_access(page)
        size = os.path.getsize(upload_path)
        await set_media_files_background(page, upload_path)
        await self._wait_media_ready(ctx, state, size)

        ctx.progress(6, "Đang bấm Đăng (Post).")
        await self._close_suggestions(page)
        button = await self._enabled_submit(page)
        await async_wait.sleep(1.2)  # X re-renders the button right after the video is processed
        await self._check_before_post(page, text, button)
        ctx.mark_submitted()
        try:
            await button.click(timeout=8000)
        except Exception:
            if not state["request_sent"]:
                ctx.submitted = False  # the click never reached X: this is a plain failure, not "unconfirmed"
                raise

        return await self._confirm(ctx, state)

    # ── steps ─────────────────────────────────────────────────────────────────────────────────────
    async def _wait_signed_in(self, ctx: UploadContext) -> None:
        page = ctx.page
        deadline = asyncio.get_running_loop().time() + 30
        while asyncio.get_running_loop().time() < deadline:
            await self._check_access(page)
            problem = x_page_problem(page.url)
            if problem:
                raise RuntimeError(problem)
            for selector in SIGNED_IN_MARKERS:
                if await page.locator(selector).first.count():
                    return
            await async_wait.sleep(0.5)
        raise RuntimeError("Không thấy giao diện X đã đăng nhập sau 30 giây (trang tải chậm hoặc chưa đăng nhập).")

    async def _open_composer(self, ctx: UploadContext) -> None:
        page = ctx.page
        button = page.locator(NEW_POST_BUTTON).first
        try:
            if await button.count() and await button.is_visible():
                await button.click(timeout=5000)
                await page.locator(TEXTBOX).first.wait_for(state="visible", timeout=12000)
                return
        except Exception as exc:
            logger.debug("Không mở được trình soạn từ nút Post, dùng đường dẫn trực tiếp: %s", exc)
        await goto_with_diagnostics(
            page, COMPOSE_URL, wait_until="domcontentloaded", timeout_ms=45000, label="X", profile=ctx.profile
        )
        problem = x_page_problem(page.url)
        if problem:
            raise RuntimeError(problem)

    async def _composer(self, page):
        """The open composer. The home page has a second, inline one that lies under the dialog, so the dialog wins."""
        dialog = page.locator('[role="dialog"]').filter(has=page.locator(TEXTBOX)).last
        try:
            if await dialog.count() and await dialog.is_visible():
                return dialog
        except Exception:
            pass
        return page.locator("body")

    async def _write_text(self, ctx: UploadContext, text: str) -> None:
        """Put the caption in the box and read it back. X may redraw or drop the composer meanwhile, so every wait is
        short, the box is looked up again on each try, and a composer that is gone is opened again."""
        page = ctx.page
        problem = ""
        for attempt in range(COMPOSER_TRIES):
            await self._check_access(page)
            textbox = (await self._composer(page)).locator(TEXTBOX).first
            try:
                if not await textbox.count() or not await textbox.is_visible():
                    problem = "trình soạn bài đã biến mất"
                    await self._open_composer(ctx)
                    await self._check_access(page)
                    textbox = (await self._composer(page)).locator(TEXTBOX).first
                    await textbox.wait_for(state="visible", timeout=8000)
                try:
                    await textbox.click(timeout=4000)
                except Exception:
                    # X sometimes leaves a transparent "mask" layer over the composer that swallows the click.
                    await textbox.evaluate("element => element.focus()", timeout=3000)
                if (await textbox.inner_text(timeout=3000)).strip():  # a restored draft, or an earlier half-done try
                    await page.keyboard.press("Control+A")
                    await page.keyboard.press("Backspace")
                await page.keyboard.insert_text(text)  # one input event: no per-key suggestion popups mid-typing
                await async_wait.sleep(0.6)
                await self._close_suggestions(page)
                if same_words(await textbox.inner_text(timeout=3000), text):
                    return
                problem = "ô nhập không nhận đủ nội dung"
            except (XPostRejected, WorkloadCancelled):
                raise
            except (PlaywrightError, RuntimeError) as exc:
                problem = problem or "không bấm được vào ô nhập"
                logger.debug("[X] Lần nhập %s chưa được: %s", attempt + 1, exc)
            await async_wait.sleep(1.0)
        await self._check_access(page)
        raise RuntimeError(f"Không nhập được nội dung lên X sau {COMPOSER_TRIES} lần: {problem}. Bài chưa được đăng.")

    async def _check_before_post(self, page, text: str, button) -> None:
        """The last look before Post: right text, video attached and finished, nothing lying over the button."""
        await self._check_access(page)
        composer = await self._composer(page)
        if text and not same_words(await composer.locator(TEXTBOX).first.inner_text(timeout=5000), text):
            raise RuntimeError("Nội dung trong ô soạn của X không khớp với mô tả; Relay không bấm Đăng.")
        media = page.locator(ATTACHMENTS).last
        if not await media.count() or await media.locator('[role="progressbar"]').count():
            raise RuntimeError("Video chưa được gắn xong vào bài X; Relay không bấm Đăng.")
        deadline = asyncio.get_running_loop().time() + COVERED_SECONDS
        while not await button.evaluate(
            """el => { el.scrollIntoView({block: 'nearest'}); const r = el.getBoundingClientRect();
                const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
                return !!hit && (el === hit || el.contains(hit)); }""",
            timeout=5000,
        ):
            if asyncio.get_running_loop().time() >= deadline:
                raise RuntimeError("Có hộp thoại đang che nút Post của X; Relay không bấm Đăng. Hãy mở hồ sơ để xem.")
            await self._close_suggestions(page)
            await self._check_access(page)
            await async_wait.sleep(0.5)

    async def _close_suggestions(self, page) -> None:
        """Close a #hashtag / @mention suggestion list: it covers the Post button. Escape only when it is open,
        because Escape on a bare composer asks to discard the draft."""
        try:
            popup = page.locator(TYPEAHEAD).first
            if await popup.count() and await popup.is_visible():
                await page.keyboard.press("Escape")
                await async_wait.sleep(0.3)
        except Exception:
            pass

    async def _wait_media_ready(self, ctx: UploadContext, state: dict, size: int) -> None:
        page = ctx.page
        watch = UploadWatch(page, hard_cap_seconds=upload_budget(size))
        ctx.progress(5, "Đang chờ X tải lên và xử lý video (%.0f MB).", size / 1024 / 1024)
        try:
            while True:
                await self._check_access(page)
                if state["upload_error"]:
                    raise RuntimeError(state["upload_error"])
                status = await page.evaluate(
                    """() => {
                        const box = document.querySelector('[data-testid="attachments"]');
                        if (!box) return {present: false};
                        const bar = box.querySelector('[role="progressbar"]');
                        const failed = /failed to upload|couldn.t be uploaded|không thể tải|tải lên thất bại/i
                            .test(document.body.innerText || '');
                        return {present: true, busy: !!bar, value: bar ? bar.getAttribute('aria-valuenow') : null, failed};
                    }"""
                )
                if status.get("failed"):
                    raise RuntimeError("X báo tải video lên thất bại.")
                if status.get("present") and not status.get("busy"):
                    return
                if status.get("busy"):
                    watch.pulse(f"{status.get('value')}%")
                reason = watch.reason()
                if reason:
                    detail = f", tiến độ cuối {watch.last_label}" if watch.last_label else ""
                    raise RuntimeError(
                        f"X xử lý video quá {int(watch.elapsed())} giây ({'treo' if reason == 'stalled' else 'quá giới hạn'}{detail})."
                    )
                await async_wait.sleep(1.0)
        finally:
            watch.detach()

    async def _enabled_submit(self, page):
        deadline = asyncio.get_running_loop().time() + 60
        while asyncio.get_running_loop().time() < deadline:
            await self._check_access(page)
            composer = await self._composer(page)
            for selector in SUBMIT_BUTTONS:
                button = composer.locator(selector).first
                try:
                    if await button.count() and await button.is_visible():
                        enabled = await button.evaluate(
                            "el => !el.disabled && el.getAttribute('aria-disabled') !== 'true'"
                        )
                        if enabled:
                            return button
                except Exception:
                    continue
            await async_wait.sleep(0.5)
        raise RuntimeError("Nút Post của X vẫn bị khóa (nội dung quá dài hoặc video chưa xử lý xong).")

    async def _confirm(self, ctx: UploadContext, state: dict) -> str:
        page = ctx.page
        deadline = asyncio.get_running_loop().time() + CONFIRM_SECONDS
        while asyncio.get_running_loop().time() < deadline:
            if state["error"] is not None:
                ctx.submitted = False  # X answered with an error: nothing was posted
                raise state["error"]
            if state["post"]:
                url = STATUS_URL.format(state["post"])
                if state["name"]:
                    url = f"https://x.com/{state['name']}/status/{state['post']}"
                ctx.set_post_url(url)
                ctx.progress(6, "X đã xác nhận bài đăng: %s", url)
                await async_wait.sleep(3.0)  # let X finish its follow-up requests before the tab closes
                return f"CreateTweet {state['post']}"
            await self._check_access(page)
            href = await page.evaluate(
                """() => {
                    const link = document.querySelector('[data-testid="toast"] a[href*="/status/"]');
                    return link ? link.getAttribute('href') : '';
                }"""
            )
            if href and "/status/" in href:
                url = href if href.startswith("http") else f"https://x.com{href}"
                ctx.set_post_url(url)
                return f"toast {url}"
            await async_wait.sleep(0.7)
        return ""
