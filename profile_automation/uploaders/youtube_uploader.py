"""YouTube uploader (async): optional Shorts conversion, Studio upload dialog, checks, Public, Save.

ffmpeg runs in a worker thread so the other platforms keep moving while a video is being converted.
"""
from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path

import requests

from core.utils import logger
from profile_automation.async_browser_utils import goto_with_diagnostics, set_video_file_background
from profile_automation.uploaders.cover_image import apply_cover_image, cover_path_of
from profile_automation.uploaders.async_base import AsyncUploader, UploadContext
from profile_automation.uploaders.base_uploader import (
    POST_URL_KEY,
    UploadLimitReached,
    UploadSkipped,
)
from profile_automation.watchers.douyin_video import DouyinVideo
from services.browser import async_wait, live_view
from services.browser.fingerprint_traits import proxy_url
from services.browser.local_chromium_config import resolve_local_proxy_config
from services.integrations.diagnostic_artifact_service import arecord_browser_diagnostic
from services.publishing.youtube_shorts_converter import (
    DEFAULT_CRF,
    DEFAULT_PRESET,
    YouTubeShortsConversionError,
    already_shorts_ready,
    youtube_type_for,
    convert_to_youtube_shorts,
)

UPLOAD_URL = "https://studio.youtube.com/channel/content?d=ud"
HASHTAG_PATTERN = re.compile(r"#\S+")
YOUTUBE_CHECK_PENDING = "pending"
YOUTUBE_CHECK_COMPLETE = "complete"
YOUTUBE_CHECK_COPYRIGHT = "copyright"
YOUTUBE_CHECK_TIMEOUT = "timeout"
YOUTUBE_CHECK_LIMIT = "limit"
YOUTUBE_CHECK_DIALOG_CLOSED = "dialog_closed"
YOUTUBE_CHECK_VERIFY = "verify_identity"
# Google asks the account owner to prove who they are; Studio stays blocked until they do.
YOUTUBE_VERIFY_PATTERN = re.compile(
    r"^\s*(Xác minh danh tính của bạn|Xác minh đó là bạn|Verify your identity|Verify it.s you)\s*$",
    re.IGNORECASE,
)
YOUTUBE_VERIFY_MESSAGE = (
    "YouTube yêu cầu xác minh danh tính. Mở trình duyệt của hồ sơ, đăng nhập YouTube Studio và "
    "làm bước xác minh, rồi bấm Thử lại."
)
# Studio keeps the closed upload dialog in the DOM, so its last progress text stays readable.
# Only a visible label is live; once none is visible for this long the dialog is gone.
YOUTUBE_PROGRESS_LABEL_SELECTOR = "span.progress-label.style-scope.ytcp-video-upload-progress:visible"
YOUTUBE_DIALOG_GONE_SECONDS = 30
YOUTUBE_LIMIT_MESSAGE = (
    "YouTube báo kênh đã đạt giới hạn đăng video hằng ngày; thử lại sau khoảng 24 giờ "
    "hoặc xác minh kênh trong YouTube Studio."
)
YOUTUBE_UPLOAD_LIMIT_PATTERN = re.compile(
    r"giới hạn tải (?:video )?lên hằng ngày|daily upload limit|upload limit reached",
    re.IGNORECASE,
)
YOUTUBE_FILE_CHOOSER_SELECTOR = (
    'button[aria-label="Chọn tệp"][aria-disabled="false"], '
    'button[aria-label="Select files"][aria-disabled="false"]'
)


def _classify_youtube_check_status(labels) -> str:
    for label in labels:
        normalized = " ".join(str(label or "").split()).casefold()
        checks_complete = normalized.startswith("đã kiểm tra xong") or normalized.startswith(
            "checks complete"
        )
        if not checks_complete:
            continue
        copyright_detected = any(
            marker in normalized
            for marker in (
                "xác nhận quyền sở hữu",
                "bản quyền",
                "copyright",
            )
        )
        return YOUTUBE_CHECK_COPYRIGHT if copyright_detected else YOUTUBE_CHECK_COMPLETE
    return YOUTUBE_CHECK_PENDING

YOUTUBE_CREATE_BUTTON_SELECTOR = (
    'ytcp-button-shape button[aria-label="Tạo"][aria-disabled="false"], '
    'ytcp-button-shape button[aria-label="Create"][aria-disabled="false"]'
)
YOUTUBE_UPLOAD_MENU_ITEM_SELECTOR = 'tp-yt-paper-item[test-id="upload"]'

# Any state of the "Public" option: it is greyed out while Studio is saving, and still there.
VISIBILITY_STEP_SELECTOR = 'tp-yt-paper-radio-button[name="PUBLIC"]'
# The "Video published" box with the share link; Studio only opens it after saving.
SHARE_DIALOG_SELECTOR = "ytcp-video-share-dialog a[href]"
SAVE_BUTTON_SELECTOR = (
    '#done-button button[aria-label="Lưu"][aria-disabled="false"], '
    '#done-button button[aria-label="Xuất bản"][aria-disabled="false"], '
    '#done-button button[aria-label="Save"][aria-disabled="false"], '
    '#done-button button[aria-label="Publish"][aria-disabled="false"], '
    'ytcp-button#done-button[aria-disabled="false"] button'
)
SAVE_RETRY_SECONDS = 10
AFTER_PUBLISH_SECONDS = 5
# YouTube can take over a minute to publish after the press while Studio keeps the same screen. The tab stays
# open that long, and the public link is asked instead of the screen.
PUBLIC_LINK_WAIT_SECONDS = 120
PUBLIC_LINK_EVERY_SECONDS = 8
OEMBED_URL = "https://www.youtube.com/oembed"

PUBLIC_RADIO_SELECTOR = 'tp-yt-paper-radio-button[name="PUBLIC"][aria-disabled="false"]'
NEXT_BUTTON_SELECTOR = (
    'button[aria-label="Tiếp"][aria-disabled="false"], '
    'button[aria-label="Next"][aria-disabled="false"]'
)
MAX_NEXT_CLICKS = 6

YOUTUBE_LINK_PATTERN = re.compile(
    r"^https?://(?:www\.|m\.)?(?:youtube\.com/(?:shorts/|watch\?v=)|youtu\.be/)([A-Za-z0-9_-]{11})(?:[/?&#]|$)"
)


def youtube_video_url_from_links(hrefs, *, regular: bool = False) -> str:
    """The first video link among ``hrefs`` in the chosen YouTube format."""
    for href in hrefs or ():
        match = YOUTUBE_LINK_PATTERN.match(str(href or "").strip())
        if match:
            if regular:
                return f"https://youtube.com/watch?v={match.group(1)}"
            return f"https://youtube.com/shorts/{match.group(1)}"
    return ""


def _build_youtube_text(video_path: str, video: DouyinVideo, profile: dict) -> tuple[str, str]:
    youtube_cfg = profile.get("youtube", {})
    if profile.get("_runtime_use_original_desc", False) or youtube_cfg.get("use_original_desc", False):
        caption = str(video.desc or "").strip()
    else:
        caption = str(profile.get("_runtime_caption") or video.desc or "").strip()

    # A title typed by the user keeps the whole caption as the description.
    typed = " ".join(re.sub(r"[<>]", " ", str(profile.get("_runtime_youtube_title") or "")).split())
    if typed:
        return typed[:100].rstrip(), caption
    hashtags = HASHTAG_PATTERN.findall(caption)
    title = HASHTAG_PATTERN.sub("", caption)
    title = re.sub(r"\s+", " ", title).strip()
    if not title:
        title = Path(video_path).stem

    # YouTube title limit is 100 characters. Hashtags belong only in description.
    title = title[:100].rstrip()
    description = " ".join(dict.fromkeys(tag.strip() for tag in hashtags if tag.strip()))
    return title, description


async def youtube_upload_limit_visible(page) -> bool:
    """True when Studio shows the "daily upload limit reached" banner."""
    try:
        return await page.get_by_text(YOUTUBE_UPLOAD_LIMIT_PATTERN).count() > 0
    except Exception:
        return False


async def youtube_verification_visible(page) -> bool:
    """True when Studio shows the "Verify your identity" dialog."""
    try:
        matches = page.get_by_text(YOUTUBE_VERIFY_PATTERN)
        for index in range(await matches.count()):
            if await matches.nth(index).is_visible():
                return True
        return False
    except Exception:
        return False


async def _close_page_quietly(page) -> None:
    if page is None:
        return
    try:
        if not page.is_closed():
            await page.close()
    except Exception:
        pass


def _youtube_upload_textbox(page, *, required: bool):
    """Find an enabled field in the currently visible Studio upload form.

    Recent Studio builds keep the editor fields but no longer reliably expose
    their dialog host as ``ytcp-uploads-dialog:visible``.  Scope to the live
    contenteditable field instead; title and description remain disambiguated
    by their required state.
    """
    required_value = "true" if required else "false"
    return page.locator(
        f'div#textbox[role="textbox"][contenteditable="true"]'
        f'[aria-required="{required_value}"][aria-disabled="false"]:visible'
    ).first


def _youtube_file_chooser(page):
    """Return the actionable upload button from the Studio shell."""
    return page.locator(YOUTUBE_FILE_CHOOSER_SELECTOR).first


async def _open_youtube_upload_dialog(page):
    """Open the upload dialog through Tạo > Tải video lên and return the file chooser."""
    select_button = _youtube_file_chooser(page)
    create_button = page.locator(YOUTUBE_CREATE_BUTTON_SELECTOR).first
    # Studio no longer opens the dialog from the URL; the dialog may still be
    # open from an older redirect, in which case the button is already there.
    await create_button.or_(select_button).first.wait_for(state="visible", timeout=60000)
    try:
        # The URL may still open the dialog by itself; give it a moment.
        await select_button.wait_for(state="visible", timeout=1500)
    except Exception:
        pass
    if not await select_button.is_visible():
        await create_button.click(timeout=30000)
        await page.locator(YOUTUBE_UPLOAD_MENU_ITEM_SELECTOR).first.click(timeout=15000)
        await select_button.wait_for(state="visible", timeout=60000)
    return select_button


async def _youtube_publish_confirmation_signal(page) -> str:
    """Non-empty once Studio shows the share box or has left the Visibility step, both only after saving.

    The share box is checked first: the radios behind it can still count as visible.

    No page text is read: "Published", "Checks complete" and the like are already on screen before
    the button is pressed, and trusting them closed the tab while the video was still private.
    """
    try:
        if page.is_closed():
            return ""
        share_links = page.locator(SHARE_DIALOG_SELECTOR)
        for index in range(await share_links.count()):
            if await share_links.nth(index).is_visible():
                return "share_dialog"
        radios = page.locator(VISIBILITY_STEP_SELECTOR)
        for index in range(await radios.count()):
            if await radios.nth(index).is_visible():
                return ""
    except Exception:
        return ""
    return "visibility_step_closed"


async def _press_save(page) -> None:
    save_button = page.locator(SAVE_BUTTON_SELECTOR).first
    await save_button.wait_for(state="visible", timeout=30000)
    await _dismiss_youtube_popups(page)
    # A DOM click reaches the button even when a card is drawn over it.
    await save_button.evaluate("element => element.click()")


async def _wait_for_youtube_publish_confirmation(page, timeout_seconds: float = 45) -> str:
    started = time.monotonic()
    deadline = started + max(0, float(timeout_seconds))
    pressed_again = False
    while True:
        signal = await _youtube_publish_confirmation_signal(page)
        if signal:
            return signal
        now = time.monotonic()
        if now >= deadline:
            return ""
        if not pressed_again and now - started >= SAVE_RETRY_SECONDS:
            pressed_again = True
            try:
                # Still enabled after this long: the first press did not reach Studio.
                button = page.locator(SAVE_BUTTON_SELECTOR).first
                if await button.is_visible():
                    await button.evaluate("element => element.click()")
            except Exception as exc:
                logger.debug("Không nhấn lại được nút Lưu/Xuất bản: %s", exc)
        await async_wait.sleep(2)


def _youtube_video_is_public(url: str, profile: dict) -> bool:
    """Whether someone who is not signed in can open ``url``: YouTube refuses this for a private video or a draft.

    Uses the profile's own proxy. If that cannot be used, the answer is "not known to be public".
    """
    try:
        proxy = resolve_local_proxy_config((profile.get("browser") or {}).get("proxy"))
        server = proxy_url(proxy) if proxy else ""
        response = requests.get(
            OEMBED_URL,
            params={"format": "json", "url": url},
            proxies={"http": server, "https": server} if server else None,
            timeout=8,
        )
        return response.status_code == 200
    except Exception as exc:  # noqa: BLE001 - an extra check must never fail the upload
        logger.debug("Không kiểm tra được link công khai YouTube: %s", type(exc).__name__)
        return False


async def _wait_for_public_link(page, url: str, profile: dict) -> str:
    """Keep the tab open until the video is public or Studio moves on; "" if neither happens in time."""
    deadline = time.monotonic() + PUBLIC_LINK_WAIT_SECONDS
    while True:
        if await asyncio.to_thread(_youtube_video_is_public, url, profile):
            return "public_link"
        signal = await _youtube_publish_confirmation_signal(page)
        if signal:
            return signal
        if time.monotonic() >= deadline:
            return ""
        await async_wait.sleep(PUBLIC_LINK_EVERY_SECONDS)


async def _youtube_upload_form_visible(page) -> bool:
    try:
        return await _youtube_upload_textbox(page, required=True).is_visible()
    except Exception:
        return False


async def _wait_for_youtube_checks_complete(
    page,
    profile_id: str,
    video_id: str = "",
    timeout_seconds: int = 900,
) -> str:
    progress_labels = page.locator(YOUTUBE_PROGRESS_LABEL_SELECTOR)
    deadline = time.monotonic() + timeout_seconds
    last_text = ""
    last_log_at = 0.0
    dialog_missing_since = None

    while time.monotonic() < deadline:
        try:
            labels = await progress_labels.all_inner_texts()
        except Exception as exc:
            logger.debug(
                "[Đăng YouTube][Profile %s][Video %s] Không đọc được trạng thái kiểm tra: %s",
                profile_id,
                video_id or "-",
                exc,
            )
            labels = []

        if await youtube_upload_limit_visible(page):
            logger.warning(
                "[Đăng YouTube][Profile %s][Video %s][Bước 6/7] YouTube báo đã đạt giới hạn đăng hằng ngày.",
                profile_id,
                video_id or "-",
            )
            return YOUTUBE_CHECK_LIMIT
        if await youtube_verification_visible(page):
            logger.error(
                "[Đăng YouTube][Profile %s][Video %s][Bước 6/7] YouTube yêu cầu xác minh danh tính.",
                profile_id,
                video_id or "-",
            )
            return YOUTUBE_CHECK_VERIFY
        normalized_labels = [" ".join(label.split()) for label in labels]
        check_status = _classify_youtube_check_status(normalized_labels)
        if check_status == YOUTUBE_CHECK_COPYRIGHT:
            logger.warning(
                "[Đăng YouTube][Profile %s][Video %s][Bước 6/7] Phát hiện nội dung "
                "được xác nhận quyền sở hữu; hủy đăng video này.",
                profile_id,
                video_id or "-",
            )
            return YOUTUBE_CHECK_COPYRIGHT
        if check_status == YOUTUBE_CHECK_COMPLETE:
            logger.info(
                "[Đăng YouTube][Profile %s][Video %s][Bước 6/7] YouTube đã kiểm tra xong, không phát hiện vấn đề.",
                profile_id,
                video_id or "-",
            )
            return YOUTUBE_CHECK_COMPLETE

        visible_text = " | ".join(label for label in normalized_labels if label)
        if visible_text or await _youtube_upload_form_visible(page):
            dialog_missing_since = None
        elif dialog_missing_since is None:
            dialog_missing_since = time.monotonic()
        elif time.monotonic() - dialog_missing_since >= YOUTUBE_DIALOG_GONE_SECONDS:
            logger.error(
                "[Đăng YouTube][Profile %s][Video %s][Bước 6/7] Hộp thoại tải lên đã đóng "
                "trước khi YouTube kiểm tra xong. Trạng thái cuối=%s",
                profile_id,
                video_id or "-",
                last_text or "none",
            )
            return YOUTUBE_CHECK_DIALOG_CLOSED

        if visible_text and visible_text != last_text:
            last_text = visible_text
            live_view.note(6, visible_text)
            logger.info(
                "[Đăng YouTube][Profile %s][Video %s][Bước 6/7] Trạng thái kiểm tra: %s",
                profile_id,
                video_id or "-",
                visible_text,
            )

        now = time.monotonic()
        if now - last_log_at >= 30:
            elapsed = int(timeout_seconds - max(0, deadline - now))
            logger.info(
                "[Đăng YouTube][Profile %s][Video %s][Bước 6/7] Vẫn đang chờ kiểm tra (%s/%s giây).",
                profile_id,
                video_id or "-",
                elapsed,
                timeout_seconds,
            )
            last_log_at = now

        await async_wait.sleep(2)

    logger.error(
        "[Đăng YouTube][Profile %s][Video %s][Bước 6/7] Hết thời gian chờ kiểm tra. Trạng thái cuối=%s",
        profile_id,
        video_id or "-",
        last_text or "none",
    )
    return YOUTUBE_CHECK_TIMEOUT


async def _any_visible(locator) -> bool:
    try:
        for index in range(await locator.count()):
            if await locator.nth(index).is_visible():
                return True
    except Exception:
        return False
    return False


async def _dismiss_youtube_popups(page) -> None:
    """Close Studio's "Help us improve" survey card, which sits over the dialog's Next button.

    The card is a Google survey that may live in its own iframe, so look in every frame.
    """
    try:
        frames = list(page.frames)
    except Exception:
        frames = [page]
    for frame in frames:
        for label in ("No thanks", "Không, cảm ơn", "Không cảm ơn"):
            try:
                for button in (
                    frame.get_by_role("button", name=label, exact=True),
                    frame.get_by_text(label, exact=True),
                ):
                    if await _any_visible(button):
                        await button.first.click(timeout=2000)
                        return
            except Exception as exc:
                logger.debug("Không đóng được hộp thoại khảo sát YouTube Studio (%s): %s", label, exc)


async def _advance_to_visibility_step(page, progress=None) -> None:
    """Press Next until the Visibility step (the PUBLIC option) shows.

    The hashtag suggestion list under the description or the survey card can swallow a click,
    so counting a fixed three clicks sometimes stops one step early. Check the step instead.
    """
    public_radios = page.locator(PUBLIC_RADIO_SELECTOR)
    next_button = page.locator(NEXT_BUTTON_SELECTOR).first
    for attempt in range(1, MAX_NEXT_CLICKS + 1):
        if await _any_visible(public_radios):
            return
        await _dismiss_youtube_popups(page)
        await next_button.wait_for(state="visible", timeout=60000)
        # A DOM click reaches the button even when a card is drawn over it (a mouse click would hit the card).
        await next_button.evaluate("element => element.click()")
        if progress:
            progress(6, "Đã nhấn Tiếp (lần %s).", attempt)
        await async_wait.sleep(1)


async def _read_youtube_video_url(page, *, regular: bool = False) -> str:
    """The link YouTube Studio shows for the video being uploaded (upload dialog sidebar, or the
    "video published" dialog). Only dialogs are searched: the channel page behind them lists other
    videos, and their links must never be taken for this one. Best effort: empty when not on screen."""
    try:
        hrefs = await page.evaluate(
            "() => [...document.querySelectorAll('ytcp-uploads-dialog, ytcp-dialog')]"
            ".flatMap(d => [...d.querySelectorAll('a[href]')].map(a => a.href)"
            ".concat([...d.querySelectorAll('input')].map(i => i.value || '')))"
        )
    except Exception as exc:  # noqa: BLE001 - reading the link must never fail the upload
        logger.debug("Không đọc được link video YouTube: %s", exc)
        return ""
    return youtube_video_url_from_links(hrefs, regular=regular)


# What this video really goes up as (see youtube_type_for); the profile only holds what was chosen.
VIDEO_TYPE_KEY = "_runtime_youtube_video_type"


async def _remember_youtube_post_url(page, profile: dict, progress) -> None:
    """Store the video link in ``profile`` for the pipeline (see ``POST_URL_KEY``)."""
    if profile.get(POST_URL_KEY):
        return
    chosen = (profile.get("youtube") or {}).get("video_type")
    regular = (profile.get(VIDEO_TYPE_KEY) or chosen) == "regular"
    url = await _read_youtube_video_url(page, regular=regular)
    if url:
        profile[POST_URL_KEY] = url
        progress(7, "Link video YouTube: %s", url)


async def _select_public_visibility(page, timeout_seconds: int = 30) -> None:
    public_radios = page.locator(PUBLIC_RADIO_SELECTOR)
    deadline = time.monotonic() + timeout_seconds
    selected_radio = None

    while time.monotonic() < deadline and selected_radio is None:
        for index in range(await public_radios.count()):
            candidate = public_radios.nth(index)
            try:
                if await candidate.is_visible():
                    selected_radio = candidate
                    break
            except Exception:
                continue
        if selected_radio is None:
            await async_wait.sleep(0.5)

    if selected_radio is None:
        raise TimeoutError('Không tìm thấy lựa chọn YouTube name="PUBLIC".')

    if await selected_radio.get_attribute("aria-checked") == "true":
        return

    radio_container = selected_radio.locator("#radioContainer")
    await radio_container.wait_for(state="visible", timeout=timeout_seconds * 1000)
    await radio_container.click(force=True)

    confirmation_deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < confirmation_deadline:
        if await selected_radio.get_attribute("aria-checked") == "true":
            return
        await async_wait.sleep(0.25)

    raise TimeoutError("YouTube không xác nhận quyền hiển thị Công khai.")


class YouTubeUploader(AsyncUploader):
    platform = "youtube"
    label = "YouTube"
    entry_url = UPLOAD_URL
    total_steps = 7

    async def prepare(self, ctx: UploadContext) -> str:
        """Regular videos keep their source file; Shorts use the existing 9:16 conversion."""
        chosen = "regular" if ctx.config.get("video_type", "shorts") == "regular" else "shorts"
        kind = ctx.profile[VIDEO_TYPE_KEY] = await asyncio.to_thread(youtube_type_for, ctx.video_path, chosen)
        if kind != chosen:
            ctx.progress(2, "Video dài hơn 3 phút nên YouTube xếp là video thường." if kind == "regular"
                         else "Video dọc hoặc vuông tới 3 phút nên YouTube xếp là Shorts.")
        if kind == "regular":
            ctx.progress(2, "YouTube thường: giữ nguyên khung hình và tệp video gốc.")
            return ctx.video_path
        preset = str(ctx.config.get("preset") or DEFAULT_PRESET).strip().lower()
        crf = ctx.config.get("crf", DEFAULT_CRF)
        try:
            if await asyncio.to_thread(already_shorts_ready, ctx.video_path):
                ctx.progress(2, "Video đã đúng chuẩn Shorts (9:16); tải thẳng tệp gốc, không chuyển đổi.")
                return ctx.video_path
            ctx.progress(2, "Đang chuyển đổi video sang YouTube Shorts (preset=%s, crf=%s).", preset, crf)
            converted = await asyncio.to_thread(
                convert_to_youtube_shorts,
                ctx.video_path,
                preset=preset,
                crf=crf,
                profile_id=ctx.profile_id,
                video_id=ctx.video_id,
                priority=int(ctx.profile.get("_workload_priority", 100)),
                cancel_event=ctx.profile.get("_runtime_cancel_event"),
            )
        except (YouTubeShortsConversionError, OSError, ValueError) as exc:
            await arecord_browser_diagnostic(
                page=None, profile_id=ctx.profile_id, video_id=ctx.video_id, platform="youtube", error=exc, url=UPLOAD_URL
            )
            raise
        ctx.temp_files.append(str(converted))
        try:
            size_mb = Path(converted).stat().st_size / (1024 * 1024)
        except OSError:
            size_mb = 0
        ctx.progress(2, "Chuyển đổi hoàn tất: %s (%.1f MB).", Path(converted).name, size_mb)
        return str(converted)

    async def publish(self, ctx: UploadContext, upload_path: str) -> str:
        page = ctx.page
        progress = ctx.progress
        profile = ctx.profile
        page = ctx.page = await goto_with_diagnostics(
            page, UPLOAD_URL, wait_until="commit", label="YouTube Studio", profile=profile
        )
        select_button = await _open_youtube_upload_dialog(page)
        progress(4, "YouTube Studio đã sẵn sàng chọn tệp.")

        async def trigger_file_chooser():
            await select_button.wait_for(state="visible", timeout=60000)
            await select_button.click(force=True)

        progress(4, "Đang đưa tệp video vào YouTube Studio.")
        await set_video_file_background(page, str(upload_path), trigger_file_chooser)
        progress(4, "YouTube Studio đã nhận tệp; chờ biểu mẫu chi tiết.")

        # Studio fills the title with the file name once the form is up; filling earlier would be overwritten.
        await async_wait.wait_until(
            lambda: _title_prefilled(page), 5, step=0.5
        )
        await async_wait.sleep(0.5)
        title, hashtags = _build_youtube_text(str(upload_path), ctx.video, profile)

        title_box = _youtube_upload_textbox(page, required=True)
        await title_box.wait_for(state="visible", timeout=60000)
        await title_box.fill(title, force=True, timeout=60000)

        description_box = _youtube_upload_textbox(page, required=False)
        await description_box.wait_for(state="visible", timeout=30000)
        await description_box.fill(hashtags, force=True, timeout=30000)
        try:
            # Typing #tags opens a suggestion list that covers the dialog; moving focus closes it.
            await title_box.focus(timeout=5000)
        except Exception as exc:
            logger.debug("Không thể đóng gợi ý hashtag YouTube: %s", exc)
        await _dismiss_youtube_popups(page)
        use_original = bool(profile.get("_runtime_use_original_desc", False) or ctx.config.get("use_original_desc", False))
        progress(
            5,
            "Đã nhập tiêu đề (%s ký tự) và mô tả (%s ký tự), nguồn=%s.",
            len(title),
            len(hashtags),
            "mô tả gốc" if use_original else "mô tả cấu hình",
        )

        await _apply_youtube_thumbnail(page, cover_path_of(profile), progress)

        progress(6, "Đang chờ YouTube tải lên và kiểm tra nội dung/bản quyền.")
        check_result = await _wait_for_youtube_checks_complete(page, ctx.profile_id, ctx.video_id)
        if check_result == YOUTUBE_CHECK_COPYRIGHT:
            raise UploadSkipped("YouTube phát hiện nội dung được xác nhận quyền sở hữu.")
        if check_result == YOUTUBE_CHECK_VERIFY:
            raise RuntimeError(YOUTUBE_VERIFY_MESSAGE)
        if check_result == YOUTUBE_CHECK_LIMIT:
            raise UploadLimitReached(YOUTUBE_LIMIT_MESSAGE)
        if check_result == YOUTUBE_CHECK_DIALOG_CLOSED:
            raise RuntimeError(
                "Hộp thoại tải lên YouTube Studio tự đóng trước khi kiểm tra xong; "
                "video có thể đang nằm ở dạng bản nháp trong YouTube Studio."
            )
        if check_result != YOUTUBE_CHECK_COMPLETE:
            raise RuntimeError("YouTube không hoàn tất kiểm tra nội dung trong thời gian chờ.")

        await _advance_to_visibility_step(page, progress)
        await _select_public_visibility(page, timeout_seconds=30)
        progress(6, "Đã chọn quyền hiển thị Công khai.")
        await _remember_youtube_post_url(page, profile, progress)

        # A link that already opens before the press proves nothing afterwards.
        link = str(profile.get(POST_URL_KEY) or "")
        link_is_proof = bool(link) and not await asyncio.to_thread(_youtube_video_is_public, link, profile)

        progress(7, "Đang chờ và nhấn nút Lưu/Xuất bản.")
        ctx.mark_submitted()
        try:
            await _press_save(page)
        except Exception:
            ctx.submitted = False  # the button was never pressed
            raise
        progress(7, "Đã nhấn Lưu/Xuất bản; đang chờ YouTube xác nhận.")
        confirmation = await _wait_for_youtube_publish_confirmation(page)
        await _remember_youtube_post_url(page, profile, progress)
        if not confirmation and link_is_proof:
            progress(7, "YouTube đang xuất bản lâu hơn thường lệ; đang chờ video hiện công khai.")
            confirmation = await _wait_for_public_link(page, link, profile)
        if not confirmation:
            progress(7, "Không thấy YouTube xác nhận; lệnh xuất bản đã được gửi.", level="warning")
            return ""
        progress(7, "YouTube đã xác nhận xuất bản (%s).", confirmation)
        await async_wait.sleep(AFTER_PUBLISH_SECONDS)  # let Studio finish its requests before the tab goes away
        return confirmation


async def _apply_youtube_thumbnail(page, cover: str, progress) -> None:
    """Set the thumbnail and check that YouTube kept it.

    A channel without a verified phone number gets the preview in the dialog, then the save is refused
    with ``videoStill.success = false`` and the video goes out with a frame of its own.
    """
    if not cover:
        return
    saved: list = []

    def remember(response) -> None:
        try:
            if "video_manager/metadata_update" in response.url and "videoStill" in (response.request.post_data or ""):
                saved.append(response)
        except Exception:  # noqa: BLE001 - watching must never disturb the upload
            pass

    page.on("response", remember)
    try:
        if not await apply_cover_image(page, cover, platform="YouTube", progress=progress, step=5):
            return
        await async_wait.wait_until(lambda: bool(saved), 20, step=0.5)
        if saved and (await saved[-1].json()).get("videoStill", {}).get("success") is False:
            progress(
                5,
                "YouTube từ chối ảnh bìa riêng: kênh cần xác minh số điện thoại (youtube.com/verify). "
                "Video đăng với ảnh bìa mặc định.",
                level="warning",
            )
    except Exception as exc:  # noqa: BLE001 - the video must still be published
        logger.debug("Không đọc được kết quả lưu ảnh bìa YouTube: %s", exc)
    finally:
        page.remove_listener("response", remember)


async def _title_prefilled(page) -> bool:
    return bool((await _youtube_upload_textbox(page, required=True).inner_text(timeout=500)).strip())
