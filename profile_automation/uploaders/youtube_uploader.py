import os
import re
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path


import core.config as config
from core.utils import logger
from profile_automation.browser_utils import set_video_file_background
from profile_automation.uploaders.base_uploader import (
    POST_URL_KEY,
    UPLOAD_ERROR_KEY,
    BaseUploader,
    UploadLimitReached,
    UploadSkipped,
    UploadUnconfirmed,
)
from profile_automation.uploaders.first_navigation import goto_with_diagnostics
from profile_automation.uploaders.upload_log import log_upload_section
from profile_automation.watchers.douyin_video import DouyinVideo
from services.browser import live_view
from services.browser.shared_browser_pump import sleep as pump_sleep, wait_until
from services.publishing.youtube_shorts_converter import (
    DEFAULT_CRF,
    DEFAULT_PRESET,
    YouTubeShortsConversionError,
    already_shorts_ready,
    convert_to_youtube_shorts,
)
from services.browser.browser_profile_service import (
    browser_profile_label,
    connected_browser_profile as connected_gemlogin_profile,
    create_background_page,
)
from services.integrations.diagnostic_artifact_service import attach_response_trace, record_browser_diagnostic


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


def youtube_upload_limit_visible(page) -> bool:
    """True when Studio shows the "daily upload limit reached" banner."""
    try:
        return page.get_by_text(YOUTUBE_UPLOAD_LIMIT_PATTERN).count() > 0
    except Exception:
        return False
YOUTUBE_FILE_CHOOSER_SELECTOR = (
    'button[aria-label="Chọn tệp"][aria-disabled="false"], '
    'button[aria-label="Select files"][aria-disabled="false"]'
)


def youtube_verification_visible(page) -> bool:
    """True when Studio shows the "Verify your identity" dialog."""
    try:
        matches = page.get_by_text(YOUTUBE_VERIFY_PATTERN)
        return any(matches.nth(index).is_visible() for index in range(matches.count()))
    except Exception:
        return False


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


def _close_page_quietly(page) -> None:
    if page is None:
        return
    try:
        if not page.is_closed():
            page.close()
    except Exception:
        pass


@contextmanager
def _record_page_error_before_close(
    page,
    *,
    profile_id: str,
    video_id: str,
    url: str,
    last_response: dict,
    state: dict,
    get_page=None,
    get_last_response=None,
):
    """Persist the live YouTube page before ExitStack closes it.

    ``get_page`` / ``get_last_response`` take precedence, so a tab opened later (after a retry) is the one recorded.
    """
    try:
        yield
    except UploadSkipped:
        raise
    except Exception as exc:
        if get_page is not None:
            page = get_page()
        if get_last_response is not None:
            last_response = get_last_response()
        record_browser_diagnostic(
            page=page,
            profile_id=profile_id,
            video_id=video_id,
            platform="youtube",
            error=exc,
            url=url,
            last_response=last_response,
        )
        state["recorded"] = True
        raise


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
YOUTUBE_CREATE_BUTTON_SELECTOR = (
    'ytcp-button-shape button[aria-label="Tạo"][aria-disabled="false"], '
    'ytcp-button-shape button[aria-label="Create"][aria-disabled="false"]'
)
YOUTUBE_UPLOAD_MENU_ITEM_SELECTOR = 'tp-yt-paper-item[test-id="upload"]'


def _youtube_file_chooser(page):
    """Return the actionable upload button from the Studio shell."""
    return page.locator(YOUTUBE_FILE_CHOOSER_SELECTOR).first


def _open_youtube_upload_dialog(page):
    """Open the upload dialog through Tạo > Tải video lên and return the file chooser."""
    select_button = _youtube_file_chooser(page)
    create_button = page.locator(YOUTUBE_CREATE_BUTTON_SELECTOR).first
    # Studio no longer opens the dialog from the URL; the dialog may still be
    # open from an older redirect, in which case the button is already there.
    create_button.or_(select_button).first.wait_for(state="visible", timeout=60000)
    try:
        # The URL may still open the dialog by itself; give it a moment.
        select_button.wait_for(state="visible", timeout=1500)
    except Exception:
        pass
    if not select_button.is_visible():
        create_button.click(timeout=30000)
        page.locator(YOUTUBE_UPLOAD_MENU_ITEM_SELECTOR).first.click(timeout=15000)
        select_button.wait_for(state="visible", timeout=60000)
    return select_button


# Any state of the "Public" option: it is greyed out while Studio is saving, and still there.
VISIBILITY_STEP_SELECTOR = 'tp-yt-paper-radio-button[name="PUBLIC"]'
SAVE_BUTTON_SELECTOR = (
    '#done-button button[aria-label="Lưu"][aria-disabled="false"], '
    '#done-button button[aria-label="Xuất bản"][aria-disabled="false"], '
    '#done-button button[aria-label="Save"][aria-disabled="false"], '
    '#done-button button[aria-label="Publish"][aria-disabled="false"], '
    'ytcp-button#done-button[aria-disabled="false"] button'
)
SAVE_RETRY_SECONDS = 10
AFTER_PUBLISH_SECONDS = 5


def _youtube_publish_confirmation_signal(page) -> str:
    """Non-empty once Studio has left the Visibility step, which it does only after saving.

    No page text is read: "Published", "Checks complete" and the like are already on screen before
    the button is pressed, and trusting them closed the tab while the video was still private.
    """
    try:
        if page.is_closed():
            return ""
        radios = page.locator(VISIBILITY_STEP_SELECTOR)
        for index in range(radios.count()):
            if radios.nth(index).is_visible():
                return ""
    except Exception:
        return ""
    return "visibility_step_closed"


def _press_save(page) -> None:
    save_button = page.locator(SAVE_BUTTON_SELECTOR).first
    save_button.wait_for(state="visible", timeout=30000)
    _dismiss_youtube_popups(page)
    # A DOM click reaches the button even when a card is drawn over it.
    save_button.evaluate("element => element.click()")


def _wait_for_youtube_publish_confirmation(page, timeout_seconds: float = 45) -> str:
    started = time.monotonic()
    deadline = started + max(0, float(timeout_seconds))
    pressed_again = False
    while True:
        signal = _youtube_publish_confirmation_signal(page)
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
                if button.is_visible():
                    button.evaluate("element => element.click()")
            except Exception as exc:
                logger.debug("Không nhấn lại được nút Lưu/Xuất bản: %s", exc)
        pump_sleep(2)


def _build_youtube_text(video_path: str, video: DouyinVideo, profile: dict) -> tuple[str, str]:
    youtube_cfg = profile.get("youtube", {})
    if profile.get("_runtime_use_original_desc", False) or youtube_cfg.get("use_original_desc", False):
        caption = str(video.desc or "").strip()
    else:
        caption = str(profile.get("_runtime_caption") or video.desc or "").strip()

    hashtags = HASHTAG_PATTERN.findall(caption)
    title = HASHTAG_PATTERN.sub("", caption)
    title = re.sub(r"\s+", " ", title).strip()
    if not title:
        title = Path(video_path).stem

    # YouTube title limit is 100 characters. Hashtags belong only in description.
    title = title[:100].rstrip()
    description = " ".join(dict.fromkeys(tag.strip() for tag in hashtags if tag.strip()))
    return title, description


def _youtube_upload_form_visible(page) -> bool:
    try:
        return _youtube_upload_textbox(page, required=True).is_visible()
    except Exception:
        return False


def _wait_for_youtube_checks_complete(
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
            labels = progress_labels.all_inner_texts()
        except Exception as exc:
            logger.debug(
                "[Đăng YouTube][Profile %s][Video %s] Không đọc được trạng thái kiểm tra: %s",
                profile_id,
                video_id or "-",
                exc,
            )
            labels = []

        if youtube_upload_limit_visible(page):
            logger.warning(
                "[Đăng YouTube][Profile %s][Video %s][Bước 6/7] YouTube báo đã đạt giới hạn đăng hằng ngày.",
                profile_id,
                video_id or "-",
            )
            return YOUTUBE_CHECK_LIMIT
        if youtube_verification_visible(page):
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
        if visible_text or _youtube_upload_form_visible(page):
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

        pump_sleep(2)

    logger.error(
        "[Đăng YouTube][Profile %s][Video %s][Bước 6/7] Hết thời gian chờ kiểm tra. Trạng thái cuối=%s",
        profile_id,
        video_id or "-",
        last_text or "none",
    )
    return YOUTUBE_CHECK_TIMEOUT


PUBLIC_RADIO_SELECTOR = 'tp-yt-paper-radio-button[name="PUBLIC"][aria-disabled="false"]'
NEXT_BUTTON_SELECTOR = (
    'button[aria-label="Tiếp"][aria-disabled="false"], '
    'button[aria-label="Next"][aria-disabled="false"]'
)
MAX_NEXT_CLICKS = 6


def _any_visible(locator) -> bool:
    try:
        for index in range(locator.count()):
            if locator.nth(index).is_visible():
                return True
    except Exception:
        return False
    return False


def _dismiss_youtube_popups(page) -> None:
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
                    if _any_visible(button):
                        button.first.click(timeout=2000)
                        return
            except Exception as exc:
                logger.debug("Không đóng được hộp thoại khảo sát YouTube Studio (%s): %s", label, exc)


def _advance_to_visibility_step(page, progress=None) -> None:
    """Press Next until the Visibility step (the PUBLIC option) shows.

    The hashtag suggestion list under the description or the survey card can swallow a click,
    so counting a fixed three clicks sometimes stops one step early. Check the step instead.
    """
    public_radios = page.locator(PUBLIC_RADIO_SELECTOR)
    next_button = page.locator(NEXT_BUTTON_SELECTOR).first
    for attempt in range(1, MAX_NEXT_CLICKS + 1):
        if _any_visible(public_radios):
            return
        _dismiss_youtube_popups(page)
        next_button.wait_for(state="visible", timeout=60000)
        # A DOM click reaches the button even when a card is drawn over it (a mouse click would hit the card).
        next_button.evaluate("element => element.click()")
        if progress:
            progress(6, "Đã nhấn Tiếp (lần %s).", attempt)
        pump_sleep(1)


YOUTUBE_LINK_PATTERN = re.compile(
    r"^https?://(?:www\.|m\.)?(?:youtube\.com/(?:shorts/|watch\?v=)|youtu\.be/)([A-Za-z0-9_-]{11})(?:[/?&#]|$)"
)


def youtube_video_url_from_links(hrefs) -> str:
    """The first video link among ``hrefs`` as ``https://youtube.com/shorts/<id>``, or an empty string."""
    for href in hrefs or ():
        match = YOUTUBE_LINK_PATTERN.match(str(href or "").strip())
        if match:
            return f"https://youtube.com/shorts/{match.group(1)}"
    return ""


def _read_youtube_video_url(page) -> str:
    """The link YouTube Studio shows for the video being uploaded (upload dialog sidebar, or the
    "video published" dialog). Only dialogs are searched: the channel page behind them lists other
    videos, and their links must never be taken for this one. Best effort: empty when not on screen."""
    try:
        hrefs = page.evaluate(
            "() => [...document.querySelectorAll('ytcp-uploads-dialog, ytcp-dialog')]"
            ".flatMap(d => [...d.querySelectorAll('a[href]')].map(a => a.href)"
            ".concat([...d.querySelectorAll('input')].map(i => i.value || '')))"
        )
    except Exception as exc:  # noqa: BLE001 - reading the link must never fail the upload
        logger.debug("Không đọc được link video YouTube: %s", exc)
        return ""
    return youtube_video_url_from_links(hrefs)


def _remember_youtube_post_url(page, profile: dict, progress) -> None:
    """Store the video link in ``profile`` for the pipeline (see ``POST_URL_KEY``)."""
    if profile.get(POST_URL_KEY):
        return
    url = _read_youtube_video_url(page)
    if url:
        profile[POST_URL_KEY] = url
        progress(7, "Link video YouTube: %s", url)


def _select_public_visibility(page, timeout_seconds: int = 30) -> None:
    public_radios = page.locator(PUBLIC_RADIO_SELECTOR)
    deadline = time.monotonic() + timeout_seconds
    selected_radio = None

    while time.monotonic() < deadline and selected_radio is None:
        for index in range(public_radios.count()):
            candidate = public_radios.nth(index)
            try:
                if candidate.is_visible():
                    selected_radio = candidate
                    break
            except Exception:
                continue
        if selected_radio is None:
            pump_sleep(0.5)

    if selected_radio is None:
        raise TimeoutError('Không tìm thấy lựa chọn YouTube name="PUBLIC".')

    if selected_radio.get_attribute("aria-checked") == "true":
        return

    radio_container = selected_radio.locator("#radioContainer")
    radio_container.wait_for(state="visible", timeout=timeout_seconds * 1000)
    radio_container.click(force=True)

    confirmation_deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < confirmation_deadline:
        if selected_radio.get_attribute("aria-checked") == "true":
            return
        pump_sleep(0.25)

    raise TimeoutError("YouTube không xác nhận quyền hiển thị Công khai.")


class YouTubeUploader(BaseUploader):
    def upload(self, video_path: str, video: DouyinVideo, profile: dict) -> bool:
        profile_id = str(profile.get("id", "1"))
        video_id = str(video.aweme_id)
        youtube_cfg = profile.get("youtube", {})
        gemlogin_profile_id = str(youtube_cfg.get("gemlogin_profile_id") or profile_id).strip()
        preset = str(youtube_cfg.get("preset") or DEFAULT_PRESET).strip().lower()
        crf = youtube_cfg.get("crf", DEFAULT_CRF)
        browser_label = browser_profile_label(gemlogin_profile_id, profile)
        started_at = time.monotonic()
        source_name = Path(video_path).name
        try:
            source_size_mb = os.path.getsize(video_path) / (1024 * 1024)
        except OSError:
            source_size_mb = 0

        def progress(step: int, message: str, *args, level: str = "info") -> None:
            getattr(logger, level)(
                f"[Đăng YouTube][Profile %s][Video %s][Bước {step}/7 · +%ds] {message}",
                profile_id,
                video_id,
                int(time.monotonic() - started_at),
                *args,
            )

        log_upload_section("YouTube", profile_id, video_id, "Bắt đầu")
        logger.info(
            "[Đăng YouTube][Profile %s][Video %s] THÔNG TIN | tệp=%s | dung lượng=%.1f MB | trình duyệt=%s",
            profile_id,
            video_id,
            source_name,
            source_size_mb,
            browser_label,
        )

        progress(1, "Kiểm tra tệp đầu vào.")
        if not os.path.isfile(video_path):
            logger.error(
                "[Đăng YouTube][Profile %s][Video %s] THẤT BẠI | không tìm thấy tệp=%s",
                profile_id,
                video_id,
                video_path,
            )
            log_upload_section(
                "YouTube", profile_id, video_id, "Kết thúc", status="Thất bại", level="error"
            )
            return False

        converted_path = None  # the temporary file made here, deleted afterwards; never the source
        upload_succeeded = False
        publish_confirmation = ""
        try:
            if already_shorts_ready(video_path):
                upload_path = Path(video_path)
                progress(2, "Video đã đúng chuẩn Shorts (9:16); tải thẳng tệp gốc, không chuyển đổi.")
            else:
                progress(2, "Đang chuyển đổi video sang YouTube Shorts (preset=%s, crf=%s).", preset, crf)
                converted_path = convert_to_youtube_shorts(
                    video_path,
                    preset=preset,
                    crf=crf,
                    profile_id=profile_id,
                    video_id=str(video.aweme_id),
                    priority=int(profile.get("_workload_priority", 100)),
                    cancel_event=profile.get("_runtime_cancel_event"),
                )
                try:
                    converted_size_mb = os.path.getsize(converted_path) / (1024 * 1024)
                except OSError:
                    converted_size_mb = 0
                progress(
                    2,
                    "Chuyển đổi hoàn tất: %s (%.1f MB).",
                    Path(converted_path).name,
                    converted_size_mb,
                )
                upload_path = converted_path
        except (YouTubeShortsConversionError, OSError, ValueError) as exc:
            profile[UPLOAD_ERROR_KEY] = str(exc)
            logger.error(
                "[Đăng YouTube][Profile %s][Video %s] THẤT BẠI ở bước chuyển đổi sau %.1f giây | lỗi=%s",
                profile_id,
                video_id,
                time.monotonic() - started_at,
                exc,
            )
            record_browser_diagnostic(
                profile_id=profile_id,
                video_id=str(video.aweme_id),
                platform="youtube",
                error=exc,
                url=UPLOAD_URL,
            )
            log_upload_section(
                "YouTube", profile_id, video_id, "Kết thúc", status="Thất bại", level="error"
            )
            return False

        page = None
        response_trace: dict = {}
        diagnostic_state = {"recorded": False}
        try:
            progress(3, "Đang kết nối Chromium %s.", browser_label)
            with connected_gemlogin_profile(
                gemlogin_profile_id,
                config.API_URL,
                profile_config=profile,
            ) as browser, ExitStack() as page_cleanup:
                progress(3, "Đã kết nối Chromium thành công.")
                if not browser.contexts:
                    raise RuntimeError("Không tìm thấy phiên trình duyệt sau khi kết nối CDP.")

                context = browser.contexts[0]
                progress(4, "Đang tạo tab nền và mở YouTube Studio.")
                page = create_background_page(browser, context)
                page_cleanup.callback(_close_page_quietly, page)
                live_view.watch(page, f"youtube_{profile_id}")
                page_cleanup.callback(live_view.stop)  # runs before the page closes
                response_trace = attach_response_trace(page)
                upload_url = UPLOAD_URL
                page_cleanup.enter_context(
                    _record_page_error_before_close(
                        page,
                        profile_id=profile_id,
                        video_id=video_id,
                        url=upload_url,
                        last_response=response_trace,
                        get_page=lambda: page,
                        get_last_response=lambda: response_trace,
                        state=diagnostic_state,
                    )
                )
                try:
                    page.emulate_media(color_scheme="light", reduced_motion="reduce")
                except Exception as exc:
                    logger.debug("Không thể cố định giao diện YouTube Studio: %s", exc)
                # Studio là single-page app: DOMContentLoaded có thể chờ lâu
                # dù nút chọn tệp đã dùng được. Đợi đúng điều kiện cần upload.

                page = goto_with_diagnostics(
                    page,
                    upload_url,
                    wait_until="commit",
                    label="YouTube Studio",
                    profile=profile,
                )
                select_button = _open_youtube_upload_dialog(page)
                progress(4, "YouTube Studio đã sẵn sàng chọn tệp.")

                def trigger_youtube_file_chooser():
                    select_button.wait_for(state="visible", timeout=60000)
                    select_button.click(force=True)

                progress(4, "Đang đưa tệp video vào YouTube Studio.")
                set_video_file_background(
                    page,
                    str(upload_path),
                    trigger_youtube_file_chooser,
                )
                progress(4, "YouTube Studio đã nhận tệp; chờ biểu mẫu chi tiết.")

                # Studio fills the title with the file name once the form is up; filling earlier would be overwritten.
                wait_until(
                    lambda: _youtube_upload_textbox(page, required=True).inner_text(timeout=500).strip(),
                    5,
                    step=0.5,
                    sleep_with=pump_sleep,
                )
                pump_sleep(0.5)
                title, hashtags = _build_youtube_text(str(upload_path), video, profile)

                title_box = _youtube_upload_textbox(page, required=True)
                title_box.wait_for(state="visible", timeout=60000)
                title_box.fill(title, force=True, timeout=60000)

                description_box = _youtube_upload_textbox(page, required=False)
                description_box.wait_for(state="visible", timeout=30000)
                description_box.fill(hashtags, force=True, timeout=30000)
                try:
                    # Typing #tags opens a suggestion list that covers the dialog; moving focus closes it.
                    title_box.focus(timeout=5000)
                except Exception as exc:
                    logger.debug("Không thể đóng gợi ý hashtag YouTube: %s", exc)
                _dismiss_youtube_popups(page)
                use_original = bool(
                    profile.get("_runtime_use_original_desc", False)
                    or youtube_cfg.get("use_original_desc", False)
                )
                progress(
                    5,
                    "Đã nhập tiêu đề (%s ký tự) và mô tả hashtag (%s ký tự), nguồn=%s.",
                    len(title),
                    len(hashtags),
                    "mô tả gốc" if use_original else "mô tả cấu hình",
                )

                progress(6, "Đang chờ YouTube tải lên và kiểm tra nội dung/bản quyền.")
                check_result = _wait_for_youtube_checks_complete(
                    page,
                    profile_id,
                    video_id,
                )
                if check_result == YOUTUBE_CHECK_COPYRIGHT:
                    raise UploadSkipped(
                        "YouTube phát hiện nội dung được xác nhận quyền sở hữu."
                    )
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

                _advance_to_visibility_step(page, progress)

                _select_public_visibility(page, timeout_seconds=30)
                progress(6, "Đã chọn quyền hiển thị Công khai.")
                _remember_youtube_post_url(page, profile, progress)

                progress(7, "Đang chờ và nhấn nút Lưu/Xuất bản.")
                _press_save(page)
                progress(7, "Đã nhấn Lưu/Xuất bản; đang chờ YouTube xác nhận.")
                publish_confirmation = _wait_for_youtube_publish_confirmation(page)
                _remember_youtube_post_url(page, profile, progress)
                if publish_confirmation:
                    progress(7, "YouTube đã xác nhận xuất bản (%s).", publish_confirmation)
                    # Let Studio finish its requests before the tab goes away.
                    pump_sleep(AFTER_PUBLISH_SECONDS)
                else:
                    progress(
                        7,
                        "Không đọc được thông báo xác nhận sau 45 giây; lệnh xuất bản đã được gửi.",
                        level="warning",
                    )
                    record_browser_diagnostic(
                        page=page,
                        profile_id=profile_id,
                        video_id=video_id,
                        platform="youtube",
                        error=RuntimeError("YouTube không xác nhận xuất bản trong 45 giây."),
                        url=UPLOAD_URL,
                        last_response=response_trace,
                    )
                upload_succeeded = True

        except UploadSkipped as exc:
            logger.warning(
                "[Đăng YouTube][Profile %s][Video %s] BỎ QUA sau %.1f giây | lý do=%s",
                profile_id,
                video_id,
                time.monotonic() - started_at,
                exc,
            )
            log_upload_section(
                "YouTube", profile_id, video_id, "Kết thúc", status="Bỏ qua", level="warning"
            )
            raise
        except UploadLimitReached as exc:
            logger.warning(
                "[Đăng YouTube][Profile %s][Video %s] ĐẠT GIỚI HẠN ĐĂNG sau %.1f giây | %s",
                profile_id,
                video_id,
                time.monotonic() - started_at,
                exc,
            )
            log_upload_section(
                "YouTube", profile_id, video_id, "Kết thúc", status="Đạt giới hạn", level="warning"
            )
            raise
        except Exception as exc:
            profile[UPLOAD_ERROR_KEY] = str(exc)
            logger.exception(
                "[Đăng YouTube][Profile %s][Video %s] THẤT BẠI sau %.1f giây | lỗi=%s",
                profile_id,
                video_id,
                time.monotonic() - started_at,
                exc,
            )
            if not diagnostic_state["recorded"]:
                record_browser_diagnostic(
                    page=page,
                    profile_id=profile_id,
                    video_id=str(video.aweme_id),
                    platform="youtube",
                    error=exc,
                    url=UPLOAD_URL,
                    last_response=response_trace,
                )
        finally:
            if page is not None:
                _close_page_quietly(page)
            if converted_path is not None:
                try:
                    Path(converted_path).unlink(missing_ok=True)
                    logger.info("[Profile %s] Đã xóa video 9:16 tạm: %s", profile_id, converted_path)
                except OSError as exc:
                    logger.warning("Không thể xóa video 9:16 tạm %s: %s", converted_path, exc)

        if upload_succeeded and publish_confirmation:
            logger.info(
                "[Đăng YouTube][Profile %s][Video %s] HOÀN TẤT THÀNH CÔNG sau %.1f giây | xác nhận=%s",
                profile_id,
                video_id,
                time.monotonic() - started_at,
                publish_confirmation,
            )
        elif upload_succeeded:
            logger.warning(
                "[Đăng YouTube][Profile %s][Video %s] HOÀN TẤT GỬI XUẤT BẢN sau %.1f giây | chưa đọc được xác nhận hiển thị từ YouTube.",
                profile_id,
                video_id,
                time.monotonic() - started_at,
            )
        log_upload_section(
            "YouTube",
            profile_id,
            video_id,
            "Kết thúc",
            status=(
                "Thành công"
                if upload_succeeded and publish_confirmation
                else "Chưa xác nhận"
                if upload_succeeded
                else "Thất bại"
            ),
            level=(
                "info"
                if upload_succeeded and publish_confirmation
                else "warning"
                if upload_succeeded
                else "error"
            ),
        )
        if upload_succeeded and not publish_confirmation:
            raise UploadUnconfirmed(
                "YouTube đã nhận thao tác Xuất bản nhưng không xác nhận trong 45 giây; "
                "chưa thể kết luận video đã được đăng."
            )
        return upload_succeeded
