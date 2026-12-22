"""Facebook photo posts: Photo/video -> images -> text -> (Next) -> Post."""
from __future__ import annotations

import asyncio
import time

from profile_automation.async_browser_utils import goto_with_diagnostics, set_media_files_background
from profile_automation.uploaders.async_base import UploadContext
from profile_automation.uploaders.photo_post import facebook_story_url
from services.browser import async_wait

HOME = "https://www.facebook.com/me"
PHOTO_BUTTONS = ("Ảnh/video", "Photo/video")
NEXT_BUTTONS = ("Tiếp", "Next")
POST_BUTTONS = ("Đăng", "Post")
PHOTO_UPLOAD_SECONDS = 300
CONFIRM_SECONDS = 90


def _dialog(page):
    """The composer: the dialog that has the text box."""
    return page.locator('div[role="dialog"]').filter(
        has=page.locator('div[contenteditable="true"][role="textbox"]')
    ).last


async def _enabled_button(scope, labels: tuple[str, ...]):
    for label in labels:
        button = scope.locator(f'[role="button"][aria-label="{label}"]').last
        try:
            if await button.count() and await button.is_visible() \
                    and await button.get_attribute("aria-disabled") != "true":
                return button
        except Exception:
            continue
    return None


async def publish_photos(uploader_module, ctx: UploadContext, images: list[str]) -> str:
    """Return a confirmation text, or "" when Post was pressed but nothing confirmed it."""
    page = ctx.page
    ctx.progress(3, "Đang mở trang Facebook.")
    page = ctx.page = await goto_with_diagnostics(
        page, HOME, wait_until="domcontentloaded", label="Facebook", profile=ctx.profile
    )
    uploader_module._raise_if_checkpoint(page)

    ctx.progress(4, "Đang đưa %s ảnh vào trình soạn bài Facebook.", len(images))
    await set_media_files_background(
        page, images, lambda: uploader_module._click_aria_button(page, PHOTO_BUTTONS, timeout_ms=60000)
    )
    dialog = _dialog(page)
    await dialog.wait_for(state="visible", timeout=60000)

    ctx.progress(5, "Đang chờ Facebook nhận ảnh.")
    await async_wait.sleep(3.0)
    caption = ctx.caption()
    if caption:
        ctx.progress(6, "Đang nhập nội dung (%s ký tự).", len(caption))
        await dialog.locator('div[contenteditable="true"][role="textbox"]').first.click()
        await page.keyboard.insert_text(caption)
        await async_wait.sleep(0.8)

    state = {"url": ""}

    async def on_response(response) -> None:
        if not ctx.submitted or "/api/graphql" not in str(response.url or ""):
            return
        try:
            if "ComposerStoryCreateMutation" not in str(response.request.post_data or ""):
                return
            state["url"] = facebook_story_url(await response.text()) or state["url"]
        except Exception:
            pass

    page.on("response", on_response)

    deadline = time.monotonic() + PHOTO_UPLOAD_SECONDS
    post = None
    while post is None and time.monotonic() < deadline:
        uploader_module._raise_if_checkpoint(page)
        dialog = page.locator('div[role="dialog"]').last
        post = await _enabled_button(dialog, POST_BUTTONS)
        if post is None:
            following = await _enabled_button(dialog, NEXT_BUTTONS)
            if following is not None:
                await following.click()
            await asyncio.sleep(1.0)
    if post is None:
        raise RuntimeError("Facebook không cho bấm Đăng; ảnh có thể chưa tải xong hoặc giao diện đã đổi.")

    ctx.progress(7, "Đang bấm Đăng bài ảnh.")
    ctx.mark_submitted()
    await post.click()
    await uploader_module._click_visible_text_button(
        page, ("Lúc khác", "Not now", "Maybe later"), timeout_ms=1500, required=False
    )

    deadline = time.monotonic() + CONFIRM_SECONDS
    signal = ""
    while time.monotonic() < deadline:
        if state["url"]:
            ctx.set_post_url(state["url"])
            return f'story="{state["url"]}"'
        uploader_module._raise_if_checkpoint(page)
        if not signal:
            signal = await uploader_module._facebook_publish_confirmation_signal(page)
            if signal:
                # The banner can beat the answer that carries the link; give it a moment.
                deadline = min(deadline, time.monotonic() + 8)
        await async_wait.sleep(1.0)
    return signal
