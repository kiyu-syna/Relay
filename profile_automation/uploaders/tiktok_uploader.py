import os
import re
import time
from contextlib import ExitStack
from pathlib import Path

from profile_automation.uploaders.base_uploader import POST_URL_KEY, UPLOAD_ERROR_KEY, BaseUploader, UploadSkipped, UploadUnconfirmed
from profile_automation.uploaders.tiktok_cooldown import (
    record_tiktok_upload,
    wait_for_tiktok_cooldown,
)
from profile_automation.uploaders.upload_log import log_upload_section
from profile_automation.watchers.douyin_video import DouyinVideo
from core.utils import logger
from services.browser import live_view
from services.browser.shared_browser_pump import sleep as pump_sleep, wait_until
from profile_automation.browser_utils import is_captcha_present, set_video_file_background
import core.config as config
from services.browser.browser_profile_service import (
    browser_profile_label,
    connected_browser_profile as connected_gemlogin_profile,
    create_background_page,
)
from services.integrations.diagnostic_artifact_service import attach_response_trace, record_browser_diagnostic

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


def _close_page_quietly(page) -> None:
    if page is None:
        return
    try:
        if not page.is_closed():
            page.close()
    except Exception:
        pass


def _upload_page_ready(page) -> bool:
    return page.locator('input[type="file"]').count() > 0


def _caption_prefilled(page) -> bool:
    """TikTok puts the file name into the caption box once it has taken the video; typing before that is lost."""
    box = page.locator(", ".join(CAPTION_BOX_SELECTORS)).first
    return box.is_visible() and bool(box.inner_text(timeout=500).strip())


def _visible_confirmation_texts(page) -> frozenset[str]:
    visible = set()
    for text in PUBLISH_SUCCESS_TEXTS:
        try:
            if page.get_by_text(text, exact=False).first.is_visible(timeout=300):
                visible.add(text)
        except Exception:
            continue
    return frozenset(visible)


def _publish_confirmation_signal(page, ignore: frozenset[str] = frozenset()) -> str:
    for text in PUBLISH_SUCCESS_TEXTS:
        if text in ignore:
            continue
        try:
            if page.get_by_text(text, exact=False).first.is_visible(timeout=800):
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
        for index in range(min(toasts.count(), 5)):
            txt = toasts.nth(index).inner_text(timeout=200).strip()
            if any(k in txt.casefold() for k in ("đã đăng", "published", "uploaded", "đang được", "processing", "thành công", "success", "quản lý", "manage")):
                return f'toast="{txt[:60]}"'
    except Exception:
        pass

    try:
        modal = page.locator('div[role="dialog"]:has-text("Manage"), div[role="dialog"]:has-text("Quản lý"), div[role="dialog"]:has-text("Upload"), div[role="dialog"]:has-text("Tải lên")')
        if modal.count() > 0 and modal.first.is_visible():
            return "modal_completed"
    except Exception:
        pass

    return ""


# TikTok's feature tips ("New editing features added"), mostly on the first post after signing in.
GUIDE_BUTTON_NAME = re.compile(r"^\s*(Got it|Đã hiểu|Tôi hiểu)\s*$", re.IGNORECASE)


def _dismiss_guides(page) -> int:
    """Close any tip covering the upload form; it swallows every click until it is gone. Never waits."""
    closed = 0
    for _ in range(3):  # a tour can show one tip after another
        try:
            buttons = page.get_by_role("button", name=GUIDE_BUTTON_NAME)
            button = next(
                (buttons.nth(index) for index in range(buttons.count()) if buttons.nth(index).is_visible()),
                None,
            )
            if button is None:
                break
            button.click(timeout=3000)
            closed += 1
            pump_sleep(0.3)
        except Exception as exc:  # noqa: BLE001 - a tip is optional; it must never fail the upload
            logger.debug("Không đóng được hộp hướng dẫn TikTok: %s", exc)
            break
    if closed:
        logger.info("Đã đóng %s hộp hướng dẫn của TikTok.", closed)
    return closed


def _confirm_post_while_checking(page, timeout_seconds: float = 6) -> None:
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
                if button.is_visible(timeout=500):
                    button.click(force=True)
                    return
            except Exception:
                continue
        pump_sleep(0.5)


def _wait_for_publish_confirmation(
    page,
    timeout_seconds: float = 45,
    ignore: frozenset[str] = frozenset(),
) -> str:
    deadline = time.monotonic() + max(0, float(timeout_seconds))
    while True:
        signal = _publish_confirmation_signal(page, ignore)
        if signal:
            return signal
        if time.monotonic() >= deadline:
            return ""
        pump_sleep(2)

POST_CONFIRM_SECONDS = 45
# If the upload form is still untouched this long after clicking Post, the click was ignored.
POST_RESEND_AFTER_SECONDS = 20


def _post_click_was_ignored(page, post_btn, ignore: frozenset[str] = frozenset()) -> bool:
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
    if _publish_confirmation_signal(page, ignore):
        return False
    try:
        return bool(post_btn.is_visible(timeout=1000) and post_btn.is_enabled())
    except Exception:
        return False


EXIT_PROMPT_TEXTS = ("Are you sure you want to exit", "Bạn có chắc chắn muốn thoát", "Bạn có chắc muốn thoát")
POST_BUTTON_NAME = re.compile(r"^\s*(Post|Đăng)\s*$", re.IGNORECASE)


POST_BUTTON_E2E_SELECTOR = 'button[data-e2e="post_video_button"]'


def _find_post_button(page):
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
            if int(found.count()) > 0:
                return found.last
        except Exception as exc:  # noqa: BLE001 - try the next way of finding it
            logger.debug("Không tìm được nút Đăng: %s", exc)
    return page.locator('button:has-text("Post"), button:has-text("Đăng")').last


def _describe_button(button) -> str:
    """What is about to be clicked, for the log: its text and where it is on the page."""
    try:
        text = " ".join(str(button.inner_text(timeout=1500)).split())[:40]
    except Exception:
        text = "?"
    try:
        box = button.bounding_box(timeout=1500) or {}
        where = f"x={int(box.get('x', 0))},y={int(box.get('y', 0))}"
    except Exception:
        where = "?"
    return f'"{text}" ({where})'


def _cancel_exit_prompt(page) -> bool:
    """Close TikTok's "Are you sure you want to exit?" prompt with Cancel so the draft is kept."""
    for text in EXIT_PROMPT_TEXTS:
        try:
            dialog = page.locator(f'div[role="dialog"]:has-text("{text}")').first
            if not dialog.is_visible(timeout=300):
                continue
            for label in ("Cancel", "Hủy"):
                button = dialog.get_by_role("button", name=label, exact=True)
                if button.count() and button.first.is_visible(timeout=300):
                    button.first.click(timeout=3000)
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


def watch_post_requests(page) -> list[str]:
    """Record the API calls TikTok makes after Post, with any post ids in their answers.

    The answer to the call that creates the post carries the new video's id (see ``tiktok_post_url``).
    Nothing here changes the upload.
    """
    seen: list[str] = []

    def capture(response) -> None:
        try:
            request = response.request
            if str(getattr(request, "resource_type", "")) not in {"xhr", "fetch"}:
                return
            if len(seen) >= 80:
                return
            path = response.url.split("?", 1)[0].replace("https://", "")[:110]
            entry = f"{request.method} {path} {response.status}"
            if request.method == "POST" and "json" in str(response.headers.get("content-type", "")).lower():
                ids = _find_post_ids(response.json())
                if ids:
                    entry += " ids[" + ", ".join(ids) + "]"
            seen.append(entry)
        except Exception:  # noqa: BLE001 - discovery logging must never disturb the upload
            return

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


def _click_post_and_confirm(page, post_btn, *, ignore, is_safe, progress) -> str:
    """Click Post and wait for TikTok to confirm; click once more if the first click was ignored."""

    def click() -> None:
        _dismiss_guides(page)
        progress(7, "Nhấn nút Đăng: %s.", _describe_button(post_btn))
        try:
            post_btn.click(timeout=15000)
        except Exception as exc:  # noqa: BLE001 - something covers it; the forced click ignores that check
            progress(7, "Nhấn Đăng thường không được (%s); nhấn cưỡng bức.", str(exc).splitlines()[0][:120], level="warning")
            post_btn.click(force=True)
        if not is_safe:
            _confirm_post_while_checking(page)

    click()
    progress(7, "Đã nhấn Đăng; đang chờ TikTok xác nhận.")
    confirmation = _wait_for_publish_confirmation(
        page, timeout_seconds=POST_RESEND_AFTER_SECONDS, ignore=ignore
    )
    if confirmation:
        return confirmation
    if _cancel_exit_prompt(page):
        progress(7, "TikTok hiện hộp thoại thoát trang; đã bấm Hủy để giữ bản nháp.", level="warning")
    if not _post_click_was_ignored(page, post_btn, ignore):
        return _wait_for_publish_confirmation(
            page,
            timeout_seconds=POST_CONFIRM_SECONDS - POST_RESEND_AFTER_SECONDS,
            ignore=ignore,
        )
    progress(
        7,
        "TikTok chưa phản hồi lần nhấn Đăng đầu (nút Đăng vẫn sáng, trang chưa đổi); nhấn lại một lần.",
        level="warning",
    )
    click()
    return _wait_for_publish_confirmation(
        page, timeout_seconds=POST_CONFIRM_SECONDS, ignore=ignore
    )


def _type_caption_with_tiktok_hashtags(page, caption_text: str):
    text = caption_text or ""
    cursor = 0
    for match in HASHTAG_PATTERN.finditer(text):
        prefix = text[cursor:match.start()]
        hashtag = match.group(0)
        if prefix:
            page.keyboard.type(prefix, delay=50)
        page.keyboard.type(hashtag, delay=50)
        pump_sleep(0.2)
        page.keyboard.press("Space")
        pump_sleep(0.2)
        page.keyboard.press("Backspace")
        pump_sleep(0.8)
        page.keyboard.press("Tab")
        pump_sleep(0.2)
        cursor = match.end()
    suffix = text[cursor:]
    if suffix:
        page.keyboard.type(suffix, delay=50)

class TikTokUploader(BaseUploader):
    def upload(self, video_path: str, video: DouyinVideo, profile: dict) -> bool:
        profile_id = str(profile.get("id", "1"))
        video_id = str(video.aweme_id)
        tiktok_cfg = profile.get("tiktok", {})
        gemlogin_profile_id = tiktok_cfg.get("gemlogin_profile_id")
        browser_label = browser_profile_label(gemlogin_profile_id, profile)
        started_at = time.monotonic()
        file_name = Path(video_path).name
        try:
            file_size_mb = os.path.getsize(video_path) / (1024 * 1024)
        except OSError:
            file_size_mb = 0

        def progress(step: int, message: str, *args, level: str = "info") -> None:
            getattr(logger, level)(
                f"[Đăng TikTok][Profile %s][Video %s][Bước {step}/7 · +%ds] {message}",
                profile_id,
                video_id,
                int(time.monotonic() - started_at),
                *args,
            )

        log_upload_section("TikTok", profile_id, video_id, "Bắt đầu")
        logger.info(
            "[Đăng TikTok][Profile %s][Video %s] THÔNG TIN | tệp=%s | dung lượng=%.1f MB | trình duyệt=%s",
            profile_id,
            video_id,
            file_name,
            file_size_mb,
            browser_label,
        )
        api_url = config.API_URL
        is_safe = False
        restriction_detected = False
        upload_succeeded = False
        publish_confirmation = ""
        page = None
        response_trace: dict = {}
        diagnostic_recorded = False

        try:
            progress(1, "Kiểm tra tệp đầu vào: %s (%.1f MB).", file_name, file_size_mb)
            if not os.path.isfile(video_path):
                raise FileNotFoundError(video_path)

            min_interval_min = tiktok_cfg.get("min_interval_minutes", 10)
            try:
                min_interval_sec = max(10.0, float(min_interval_min) * 60.0)
            except (TypeError, ValueError):
                min_interval_sec = 600.0
            wait_for_tiktok_cooldown(
                profile_id,
                min_interval_sec,
                cancel_event=profile.get("_runtime_cancel_event"),
            )

            progress(2, "Đang kết nối Chromium %s.", browser_label)
            with connected_gemlogin_profile(
                gemlogin_profile_id,
                api_url,
                profile_config=profile,
            ) as browser, ExitStack() as page_cleanup:
                progress(2, "Đã kết nối Chromium thành công.")
                if not browser.contexts:
                    raise RuntimeError("Không tìm thấy phiên trình duyệt sau khi kết nối CDP.")
                context = browser.contexts[0]
                try:
                    progress(3, "Đang tạo tab nền và mở TikTok Studio.")
                    page = create_background_page(browser, context)
                    page_cleanup.callback(_close_page_quietly, page)
                    live_view.watch(page, f"tiktok_{profile_id}")
                    page_cleanup.callback(live_view.stop)  # runs before the page closes
                    response_trace = attach_response_trace(page)
                    page.goto(UPLOAD_URL, wait_until="domcontentloaded", timeout=60000)
                    wait_until(lambda: _upload_page_ready(page), 5, sleep_with=pump_sleep)
                    pump_sleep(1)
                    progress(3, "TikTok Studio đã tải xong.")

                    progress(4, "Đang kiểm tra CAPTCHA.")
                    if is_captcha_present(page):
                        progress(4, "Phát hiện CAPTCHA; đang chờ người dùng xử lý.", level="warning")
                        captcha_wait = 0
                        while is_captcha_present(page):
                            if captcha_wait >= CAPTCHA_TIMEOUT_SECONDS:
                                raise RuntimeError(
                                    f"TikTok yêu cầu xác minh CAPTCHA quá {CAPTCHA_TIMEOUT_SECONDS // 60} phút chưa được xử lý. "
                                    "Mở trình duyệt của hồ sơ, giải CAPTCHA rồi bấm Thử lại."
                                )
                            pump_sleep(5)
                            captcha_wait += 5
                            if captcha_wait % 30 == 0:
                                progress(4, "Vẫn đang chờ xử lý CAPTCHA (%s giây).", captcha_wait)
                        progress(4, "CAPTCHA đã được xử lý; tiếp tục đăng.")
                    else:
                        progress(4, "Không phát hiện CAPTCHA.")

                    try:
                        client = page.context.new_cdp_session(page)
                        client.send("Browser.setDownloadBehavior", {"behavior": "default"})
                    except Exception as exc:
                        progress(5, "Không thiết lập được chế độ tải tệp: %s", exc, level="warning")

                    def trigger_tiktok_file_chooser():
                        for selector in (
                            'div.Button__content:has-text("Select video")',
                            'button:has-text("Select video")',
                            'text="Select video"',
                        ):
                            try:
                                button = page.locator(selector).first
                                if button.is_visible(timeout=3000):
                                    button.click(force=True)
                                    return
                            except Exception:
                                continue
                        page.mouse.click(CLICK_UPLOAD_X, CLICK_UPLOAD_Y)

                    progress(5, "Đang đưa tệp video vào TikTok Studio.")
                    set_video_file_background(page, video_path, trigger_tiktok_file_chooser)
                    progress(5, "TikTok Studio đã nhận tệp; chờ giao diện xử lý video.")
                    wait_until(lambda: _caption_prefilled(page), 10, step=0.5, sleep_with=pump_sleep)
                    pump_sleep(1)

                    caption_box = None
                    caption_selector = ""
                    for selector in CAPTION_BOX_SELECTORS:
                        try:
                            caption_box = page.wait_for_selector(selector, timeout=5000)
                            if caption_box:
                                caption_selector = selector
                                break
                        except Exception:
                            continue

                    if caption_box:
                        _dismiss_guides(page)
                        caption_box.click()
                        pump_sleep(0.3)
                        page.keyboard.press("Control+A")
                        page.keyboard.press("Backspace")
                        pump_sleep(0.3)
                        use_original = bool(
                            profile.get("_runtime_use_original_desc", False)
                            or tiktok_cfg.get("use_original_desc", False)
                        )
                        desc_text = str(
                            video.desc
                            if use_original
                            else profile.get("_runtime_caption") or video.desc or ""
                        ).strip()
                        _type_caption_with_tiktok_hashtags(page, desc_text)
                        page.mouse.click(10, 10)
                        pump_sleep(1)
                        progress(
                            6,
                            "Đã nhập mô tả (%s ký tự, nguồn=%s, ô nhập=%s).",
                            len(desc_text),
                            "mô tả gốc" if use_original else "mô tả cấu hình",
                            caption_selector,
                        )
                    else:
                        progress(6, "Không tìm thấy ô mô tả; giữ nguyên nội dung trên giao diện.", level="warning")

                    _dismiss_guides(page)
                    skip_checks = bool(tiktok_cfg.get("skip_checks", False))
                    if skip_checks:
                        progress(6, "Hồ sơ chọn đăng luôn: không đợi TikTok kiểm tra nội dung/bản quyền.")
                    else:
                        progress(6, "Đang chờ TikTok kiểm tra nội dung/bản quyền.")
                        page.mouse.click(475, 579)
                        pump_sleep(1)
                        page.keyboard.press("End")
                        pump_sleep(3)

                    wait_check = 0
                    while not skip_checks and wait_check < CONTENT_CHECK_TIMEOUT_SECONDS:
                        safe_vn = "Không phát hiện vấn đề nào. Tuy nhiên, video của bạn vẫn có thể bị xóa sau này"
                        safe_en = "No issues found. However, your video could still be removed later"
                        fail_vn = "Nội dung có thể sẽ bị hạn chế. Bạn vẫn có thể đăng bài"
                        fail_en = "Content may be restricted. You can still post"
                        safe_el = page.get_by_text(safe_vn).or_(page.get_by_text(safe_en)).first
                        fail_el = page.get_by_text(fail_vn).or_(page.get_by_text(fail_en)).first
                        _dismiss_guides(page)

                        if safe_el.is_visible():
                            is_safe = True
                            progress(6, "TikTok xác nhận không phát hiện vấn đề nội dung.")
                            break
                        if fail_el.is_visible():
                            restriction_detected = True
                            progress(6, "TikTok cảnh báo nội dung có thể bị hạn chế.", level="warning")
                            break
                        if wait_check % 30 == 0:
                            progress(
                                6,
                                "Vẫn đang chờ kiểm tra nội dung (%s/%s giây).",
                                wait_check,
                                CONTENT_CHECK_TIMEOUT_SECONDS,
                            )
                        pump_sleep(1)
                        wait_check += 1

                    if restriction_detected:
                        raise UploadSkipped("TikTok báo nội dung có thể bị hạn chế; đã bỏ qua video.")
                    if not is_safe and not skip_checks:
                        progress(
                            6,
                            "TikTok chưa trả kết quả kiểm tra sau %s giây; đăng luôn.",
                            CONTENT_CHECK_TIMEOUT_SECONDS,
                            level="warning",
                        )

                    progress(7, "Đang tìm và chờ nút Đăng sẵn sàng.")
                    _dismiss_guides(page)
                    post_btn = _find_post_button(page)
                    try:
                        post_btn.scroll_into_view_if_needed()
                    except Exception as exc:
                        progress(7, "Không cuộn được đến nút Đăng: %s", exc, level="warning")

                    wait_post = 0
                    while wait_post < 300 and not post_btn.is_enabled():
                        pump_sleep(2)
                        wait_post += 2
                        if wait_post % 30 == 0:
                            progress(7, "Nút Đăng chưa sẵn sàng (%s/300 giây).", wait_post)
                    if not post_btn.is_enabled():
                        raise RuntimeError("Nút Đăng không sẵn sàng sau 300 giây.")

                    already_visible = _visible_confirmation_texts(page)
                    post_requests = watch_post_requests(page)
                    publish_confirmation = _click_post_and_confirm(
                        page,
                        post_btn,
                        ignore=already_visible,
                        is_safe=is_safe,
                        progress=progress,
                    )
                    if publish_confirmation:
                        progress(
                            7,
                            "TikTok đã xác nhận yêu cầu đăng (%s).",
                            publish_confirmation,
                        )
                        progress(7, "Yêu cầu mạng sau khi nhấn Đăng: %s", " | ".join(post_requests[-25:]) or "(không có)")
                        post_url = tiktok_post_url(post_requests)
                        if post_url:
                            profile[POST_URL_KEY] = post_url
                            progress(7, "Link video TikTok: %s", post_url)
                        else:
                            progress(7, "Không đọc được link video TikTok.", level="warning")
                    else:
                        raise UploadUnconfirmed(
                            "TikTok không xác nhận bài đăng (đã nhấn Đăng, có thể đã nhấn lại một lần); "
                            "hãy kiểm tra TikTok Studio trước khi đăng lại."
                        )
                    upload_succeeded = True
                except UploadSkipped:
                    raise
                except Exception as exc:
                    record_browser_diagnostic(
                        page=page,
                        profile_id=profile_id,
                        video_id=video_id,
                        platform="tiktok",
                        error=exc,
                        url=UPLOAD_URL,
                        last_response=response_trace,
                    )
                    diagnostic_recorded = True
                    raise
                finally:
                    _close_page_quietly(page)
        except UploadSkipped as exc:
            logger.warning(
                "[Đăng TikTok][Profile %s][Video %s] BỎ QUA sau %.1f giây | lý do=%s",
                profile_id,
                video_id,
                time.monotonic() - started_at,
                exc,
            )
            log_upload_section(
                "TikTok", profile_id, video_id, "Kết thúc", status="Bỏ qua", level="warning"
            )
            raise
        except Exception as exc:
            profile[UPLOAD_ERROR_KEY] = str(exc)
            logger.error(
                "[Đăng TikTok][Profile %s][Video %s] THẤT BẠI sau %.1f giây | lỗi=%s",
                profile_id,
                video_id,
                time.monotonic() - started_at,
                exc,
            )
            if not diagnostic_recorded:
                record_browser_diagnostic(
                    page=page,
                    profile_id=profile_id,
                    video_id=video_id,
                    platform="tiktok",
                    error=exc,
                    url=UPLOAD_URL,
                    last_response=response_trace,
                )
            log_upload_section(
                "TikTok", profile_id, video_id, "Kết thúc", status="Thất bại", level="error"
            )
            return False

        if upload_succeeded:
            record_tiktok_upload(profile_id)

        if publish_confirmation:
            logger.info(
                "[Đăng TikTok][Profile %s][Video %s] HOÀN TẤT THÀNH CÔNG sau %.1f giây | xác nhận=%s",
                profile_id,
                video_id,
                time.monotonic() - started_at,
                publish_confirmation,
            )
        else:
            logger.warning(
                "[Đăng TikTok][Profile %s][Video %s] ĐÃ GỬI YÊU CẦU ĐĂNG sau %.1f giây | chưa đọc được xác nhận từ TikTok.",
                profile_id,
                video_id,
                time.monotonic() - started_at,
            )
        log_upload_section(
            "TikTok",
            profile_id,
            video_id,
            "Kết thúc",
            status="Thành công" if publish_confirmation else "Chưa xác nhận",
            level="info" if publish_confirmation else "warning",
        )
        if upload_succeeded and not publish_confirmation:
            raise UploadUnconfirmed(
                "TikTok đã nhận thao tác Đăng nhưng không xác nhận trong 45 giây; "
                "chưa thể kết luận video đã được đăng."
            )
        return upload_succeeded
