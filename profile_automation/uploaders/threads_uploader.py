"""Threads uploader: posts the video (or photos) with its text from the account's own browser profile.

Threads' web UI has no ``data-testid``; buttons are found by role and visible name inside the composer dialog, in
English, Vietnamese and Chinese because the account's interface language decides the text.

What was seen on the live site in December 2026, and what this module relies on:

* ``/intent/post`` opens the composer directly, whatever the language; signed out it goes to ``/login``. The home
  page must not be used to tell a session from none: signed out it still shows a feed and a "New thread" button.
* The file is sent as soon as it is attached (``/rupload_igvideo/`` or ``/rupload_igphoto/``). "Post" then closes the
  dialog at once while the page is still working, so a closed dialog proves nothing and the tab must stay open. (An
  observation shared by uppvision-lgtm/godam-automasi-sosmed, MIT.)
* The page then asks ``/api/v1/media/configure_text…/`` again and again. "Transcode not finished yet." comes with
  ``status: fail`` but only means "ask later"; the answer that counts carries ``media.code``.
* Only the first hashtag of a post becomes a tag; the others stay plain text.
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from profile_automation.async_browser_utils import goto_with_diagnostics, set_media_files_background
from profile_automation.uploaders.async_base import AsyncUploader, UploadContext, UploadWatch, upload_budget
from profile_automation.uploaders.base_uploader import UploadLimitReached, UploadSkipped
from profile_automation.uploaders.photo_post import images_of, validate_photos
from profile_automation.uploaders.text_limits import THREADS_TEXT_LIMIT, build_threads_text
from services.browser import async_wait

HOME_URL = "https://www.threads.com/"
COMPOSE_URL = "https://www.threads.com/intent/post"
POST_URL = "https://www.threads.com/@{}/post/{}"
POST_PATH_RE = re.compile(r"^/@([A-Za-z0-9._]+)/post/([A-Za-z0-9_-]+)(?:/media)?/?$")
HOSTS = {"threads.com", "www.threads.com", "threads.net", "www.threads.net"}

SUBMIT_RE = re.compile(r"^\s*(Post|Đăng|发布|發佈|Publicar|Publier|Posten|Posting|Kirim|投稿|게시)\s*$", re.I)
FAILED_RE = re.compile(
    r"(failed to upload|couldn.t (post|upload)|something went wrong|không (thể )?(đăng|tải)|đã xảy ra lỗi|无法发布|上传失败|出错了)",
    re.I,
)
LIMIT_RE = re.compile(r"(limit|too many|try again later|giới hạn|quá nhiều|thử lại sau|限制)", re.I)
CONFIGURE_HINT = "/api/v1/media/configure_text"
UPLOAD_HINT = "/rupload_ig"
PENDING_RE = re.compile(r"(transcode|not finished|not ready|processing)", re.I)

DIALOG = 'div[role="dialog"]'
EDITOR = 'div[contenteditable="true"][role="textbox"]'
FILE_INPUT = 'input[type="file"][accept*="image"]'

VIDEO_EXTS = frozenset({".mp4", ".mov", ".m4v"})
MAX_VIDEO_BYTES = 1024 * 1024 * 1024
DEFAULT_MAX_VIDEO_SECONDS = 5 * 60
CONFIRM_SECONDS = 120
REFUSAL_SECONDS = 6.0


def threads_page_problem(url: str) -> str:
    """A message when ``url`` shows the account is signed out or restricted; "" when fine."""
    path = urlsplit(str(url or "").lower()).path
    if path.startswith("/login") or "/accounts/login" in path:
        return "Threads chưa đăng nhập hoặc phiên đã hết hạn. Mở trình duyệt của hồ sơ và đăng nhập, rồi thử lại."
    if any(mark in path for mark in ("/challenge", "/checkpoint", "/accounts/suspended", "/accounts/disabled")):
        return "Threads yêu cầu xác minh hoặc tài khoản bị hạn chế. Hãy xử lý trong trình duyệt của hồ sơ."
    return ""


def threads_post_url(value: str) -> str:
    """The canonical address of a post, or "" when ``value`` is not one."""
    try:
        url = urlsplit(urljoin(HOME_URL, str(value or "")))
    except ValueError:
        return ""
    match = POST_PATH_RE.fullmatch(url.path)
    if url.scheme != "https" or url.netloc not in HOSTS or not match:
        return ""
    return POST_URL.format(match[1], match[2])


def post_from_configure(status: int, payload: Any) -> tuple[str, str, str]:
    """``(code, username, error)`` from a ``configure_text…`` answer; all empty while Threads is still processing."""
    if not isinstance(payload, dict):
        return "", "", f"HTTP {status}" if 400 <= status < 500 else ""
    message = str(payload.get("message") or "")
    if status >= 500:
        return "", "", ""  # a server hiccup says nothing about the post; the page asks again
    if status == 202 or (status < 400 and PENDING_RE.search(message)):
        return "", "", ""
    if str(payload.get("status") or "").lower() == "fail" or status >= 400:
        return "", "", message or f"HTTP {status}"
    media = payload.get("media") if isinstance(payload.get("media"), dict) else {}
    user = media.get("user") if isinstance(media.get("user"), dict) else {}
    code = str(media.get("code") or "")
    return (code if re.fullmatch(r"[A-Za-z0-9_-]+", code) else ""), str(user.get("username") or ""), ""


class ThreadsUploader(AsyncUploader):
    platform = "threads"
    label = "Threads"
    entry_url = HOME_URL
    total_steps = 6

    def validate(self, ctx: UploadContext) -> None:
        if images_of(ctx.profile):
            validate_photos(images_of(ctx.profile))
            return
        path = Path(ctx.video_path)
        if path.suffix.lower() not in VIDEO_EXTS:
            raise UploadSkipped(f"Threads chỉ nhận video MP4/MOV, không nhận {path.suffix or 'tệp không có đuôi'}.")
        if path.stat().st_size > MAX_VIDEO_BYTES:
            raise UploadSkipped("Video vượt giới hạn 1 GB của Threads.")
        duration = float(ctx.video.duration_seconds or 0)
        limit = int(ctx.config.get("max_video_seconds") or DEFAULT_MAX_VIDEO_SECONDS)
        if duration and duration > limit:
            raise UploadSkipped(f"Video dài {duration:.0f} giây, vượt giới hạn {limit} giây của Threads.")

    async def publish(self, ctx: UploadContext, upload_path: str) -> str:
        page = ctx.page
        images = images_of(ctx.profile)
        files = images or [upload_path]
        text = build_threads_text(ctx.caption())
        state: dict[str, Any] = {
            "code": "", "user": "", "error": "", "asked": 0, "started": 0, "sent": 0, "upload_error": "",
        }

        def on_request(request) -> None:
            url = str(request.url or "")
            if CONFIGURE_HINT in url and ctx.submitted:
                state["asked"] += 1
            elif UPLOAD_HINT in url and request.method == "POST":
                state["started"] += 1

        async def on_response(response) -> None:
            url = str(response.url or "")
            if UPLOAD_HINT in url and response.request.method == "POST":
                if response.status >= 400:
                    state["upload_error"] = f"Threads từ chối tệp (HTTP {response.status})."
                else:
                    state["sent"] += 1
                return
            if CONFIGURE_HINT not in url or not ctx.submitted:
                return
            try:
                payload = await response.json()
            except Exception:
                payload = None
            code, user, error = post_from_configure(response.status, payload)
            if code:
                state["code"], state["user"] = code, user
            elif error:
                state["error"] = error

        ctx.progress(3, "Đang mở Threads và hộp soạn bài.")
        page = ctx.page = await goto_with_diagnostics(
            page, COMPOSE_URL, wait_until="domcontentloaded", timeout_ms=60000, label="Threads", profile=ctx.profile
        )
        page.on("request", on_request)
        page.on("response", on_response)
        dialog = await self._composer(page)

        ctx.progress(4, "Đang nhập nội dung bài (%s/%s ký tự).", len(text), THREADS_TEXT_LIMIT)
        if text:
            await self._type_text(page, dialog, text)

        size = sum(os.path.getsize(path) for path in files)
        ctx.progress(5, "Đang đưa %s lên Threads (%.0f MB).", f"{len(images)} ảnh" if images else "video", size / 1024 / 1024)
        await dialog.locator(FILE_INPUT).first.wait_for(state="attached", timeout=15000)
        await set_media_files_background(page, images or upload_path)
        await self._wait_attached(ctx, dialog, state, len(files), size)

        button = await self._submit_button(page, dialog)
        ctx.progress(6, "Đang bấm Đăng và chờ Threads xử lý %s.", "bài ảnh" if images else "video")
        await async_wait.sleep(1.0)
        ctx.mark_submitted()
        try:
            await button.click(timeout=8000)
        except Exception:
            if not state["asked"] and await dialog.count():
                ctx.submitted = False  # the composer is still open: the click never reached Threads
                raise
        return await self._confirm(ctx, state, size)

    # ── steps ─────────────────────────────────────────────────────────────────────────────────────
    async def _composer(self, page):
        dialog = page.locator(DIALOG).filter(has=page.locator(EDITOR)).last
        deadline = asyncio.get_running_loop().time() + 40
        while asyncio.get_running_loop().time() < deadline:
            problem = threads_page_problem(page.url)
            if problem:
                raise RuntimeError(problem)
            if await dialog.count() and await dialog.locator(EDITOR).first.is_visible():
                return dialog
            await async_wait.sleep(0.5)
        raise RuntimeError("Hộp soạn bài của Threads không mở ra sau 40 giây (trang tải chậm hoặc giao diện đã đổi).")

    async def _type_text(self, page, dialog, text: str) -> None:
        box = dialog.locator(EDITOR).first
        await box.click(timeout=8000)
        # The space after a closing hashtag ends the tag, so no suggestion list stays open over the buttons.
        await page.keyboard.insert_text(text + (" " if len(text) < THREADS_TEXT_LIMIT else ""))
        await async_wait.sleep(0.6)
        typed = re.sub(r"\s+", "", await box.inner_text())
        if typed != re.sub(r"\s+", "", text):
            raise RuntimeError("Hộp soạn bài của Threads không nhận đủ nội dung; chưa đăng gì.")

    async def _wait_attached(self, ctx: UploadContext, dialog, state: dict, count: int, size: int) -> None:
        """Until every file has its preview and Threads has received it."""
        budget = upload_budget(size)
        # One request carries a whole file, so a big upload is silent for as long as it takes: no shorter stall limit.
        watch = UploadWatch(ctx.page, hard_cap_seconds=budget, stall_seconds=budget)
        previews = 0
        quiet_since = None
        try:
            while True:
                if state["upload_error"]:
                    raise RuntimeError(state["upload_error"])
                previews = await dialog.evaluate(
                    """root => root.querySelectorAll('video').length
                        + root.querySelectorAll('img[src^="blob:"], img[src^="data:"]').length"""
                )
                if previews >= count:
                    if state["sent"] >= count:
                        return
                    if not state["started"]:
                        # Nothing is being sent yet: this layout uploads after "Post" instead.
                        quiet_since = quiet_since or time.monotonic()
                        if time.monotonic() - quiet_since > 12:
                            return
                if not previews and watch.elapsed() > 60:
                    raise RuntimeError("Threads không nhận tệp đính kèm (không thấy bản xem trước sau 60 giây).")
                if watch.reason():
                    raise RuntimeError(
                        f"Tải tệp lên Threads quá {int(watch.elapsed())} giây (xong {state['sent']}/{count} tệp)."
                    )
                await async_wait.sleep(0.5)
        finally:
            watch.detach()

    async def _submit_button(self, page, dialog):
        deadline = asyncio.get_running_loop().time() + 30
        while asyncio.get_running_loop().time() < deadline:
            button = dialog.get_by_role("button", name=SUBMIT_RE).last
            try:
                if await button.count() and await button.is_visible() and await button.is_enabled():
                    return button
            except Exception:
                pass
            await async_wait.sleep(0.5)
        raise RuntimeError("Không thấy nút Đăng (Post) trong hộp soạn bài của Threads.")

    async def _confirm(self, ctx: UploadContext, state: dict, size: int) -> str:
        page = ctx.page
        limit = CONFIRM_SECONDS + upload_budget(size)
        watch = UploadWatch(page, hard_cap_seconds=limit, stall_seconds=max(CONFIRM_SECONDS, min(limit, 300)))
        asked = 0
        refused_at = 0.0
        try:
            while True:
                if state["code"]:
                    return await self._done(ctx, POST_URL.format(state["user"] or "_", state["code"]), "configure")
                if state["error"] and not refused_at:
                    refused_at = time.monotonic()
                # A refusal counts once the page has stopped asking, so a post that still goes out is not sent twice.
                if state["error"] and time.monotonic() - refused_at > REFUSAL_SECONDS:
                    ctx.submitted = False  # Threads answered with an error: nothing was posted
                    if LIMIT_RE.search(state["error"]):
                        raise UploadLimitReached(f"Threads từ chối vì giới hạn: {state['error']}")
                    raise RuntimeError(f"Threads từ chối bài đăng: {state['error']}")
                if state["asked"] != asked:
                    asked = state["asked"]
                    refused_at = 0.0
                    watch.pulse("processing")
                toasts = await page.evaluate(
                    """() => [...document.querySelectorAll('[role="alert"], [role="status"]')].map(el => ({
                        text: el.innerText || '', links: [...el.querySelectorAll('a[href]')].map(a => a.href)}))"""
                )
                for toast in toasts:
                    for link in toast["links"]:
                        if url := threads_post_url(link):
                            return await self._done(ctx, url, "toast")
                    if FAILED_RE.search(toast["text"]):
                        raise RuntimeError(f"Threads báo: {' '.join(toast['text'].split())[:200]}")
                if watch.reason():
                    return ""  # sent, never confirmed: the base class reports it as unconfirmed
                await async_wait.sleep(0.7)
        finally:
            watch.detach()

    async def _done(self, ctx: UploadContext, url: str, source: str) -> str:
        ctx.set_post_url(url)
        ctx.progress(6, "Threads đã xác nhận bài đăng: %s", url)
        await async_wait.sleep(2.0)  # let the page finish its follow-up requests before the tab closes
        return f"{source} {url}"
