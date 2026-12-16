import os
import re
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import Locator, Page

import core.config as config
from core.utils import logger
from profile_automation.browser_utils import set_video_file_background
from profile_automation.uploaders.base_uploader import POST_URL_KEY, UPLOAD_ERROR_KEY, BaseUploader, UploadUnconfirmed
from profile_automation.uploaders.first_navigation import goto_with_diagnostics
from profile_automation.uploaders.upload_log import log_upload_section
from profile_automation.watchers.douyin_video import DouyinVideo
from services.browser import live_view
from services.browser.shared_browser_pump import sleep as pump_sleep, wait_until
from services.browser.browser_profile_service import (
    browser_profile_label,
    connected_browser_profile as connected_gemlogin_profile,
    create_background_page,
)
from services.integrations.diagnostic_artifact_service import attach_response_trace, record_browser_diagnostic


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


def _close_page_quietly(page) -> None:
    if page is None:
        return
    try:
        if not page.is_closed():
            page.close()
    except Exception:
        pass


def _build_facebook_caption(video: DouyinVideo, profile: dict) -> str:
    facebook_cfg = profile.get("facebook", {})
    if profile.get("_runtime_use_original_desc", False) or facebook_cfg.get("use_original_desc", False):
        caption = str(video.desc or "").strip()
    else:
        caption = str(profile.get("_runtime_caption") or video.desc or "").strip()

    return caption


def _find_visible_aria_button(page: Page, labels: tuple[str, ...], timeout_ms: int) -> Locator:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        for label in labels:
            buttons = page.locator(f'[role="button"][aria-label="{label}"]')
            for index in range(buttons.count()):
                button = buttons.nth(index)
                try:
                    if button.is_visible() and button.get_attribute("aria-disabled") != "true":
                        return button
                except Exception:
                    continue
        pump_sleep(0.5)
    raise TimeoutError(f"Không tìm thấy nút đang hoạt động: {', '.join(labels)}")


def _click_aria_button(page: Page, labels: tuple[str, ...], timeout_ms: int = 60000) -> None:
    button = _find_visible_aria_button(page, labels, timeout_ms)
    button.scroll_into_view_if_needed()
    button.click(force=True)


def _click_visible_text_button(
    page: Page,
    labels: tuple[str, ...],
    timeout_ms: int = 60000,
    required: bool = True,
) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        for label in labels:
            matches = page.get_by_text(label, exact=True)
            for index in range(matches.count()):
                text_element = matches.nth(index)
                try:
                    if not text_element.is_visible():
                        continue
                    clickable = text_element.locator(
                        "xpath=ancestor::*[@role='button' or @tabindex='0'][1]"
                    )
                    target = clickable.first if clickable.count() else text_element
                    if target.get_attribute("aria-disabled") == "true":
                        continue
                    target.scroll_into_view_if_needed()
                    target.click(force=True)
                    return True
                except Exception:
                    continue
        pump_sleep(0.5)
    if required:
        raise TimeoutError(f"Không tìm thấy nút đang hoạt động: {', '.join(labels)}")
    return False


def _has_visible_match(locator: Locator) -> bool:
    for index in range(locator.count()):
        try:
            if locator.nth(index).is_visible():
                return True
        except Exception:
            continue
    return False


def _has_enabled_visible_aria_button(page: Page, labels: tuple[str, ...]) -> bool:
    for label in labels:
        buttons = page.locator(f'[role="button"][aria-label="{label}"]')
        for index in range(buttons.count()):
            try:
                button = buttons.nth(index)
                if button.is_visible() and button.get_attribute("aria-disabled") != "true":
                    return True
            except Exception:
                continue
    return False


REEL_LINK_PATTERN = re.compile(r"/reel/(\d+)")
REEL_LOOKUP_SECONDS = 90
REEL_LOOKUP_RELOAD_SECONDS = 15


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


def new_reel_url(before: list[str], after: list[str]) -> str:
    """URL of the reel that appeared between two reads of the Reels tab (the first id not seen before)."""
    for reel_id in after:
        if reel_id not in before:
            return f"https://www.facebook.com/reel/{reel_id}"
    return ""


def _read_reel_ids(page) -> list[str]:
    page.mouse.wheel(0, 1200)
    pump_sleep(1.5)
    return reel_ids_from_hrefs(page.evaluate("() => [...document.querySelectorAll('a[href*=\"/reel/\"]')].map(a => a.href)"))


def _open_reels_tab(browser, context, url: str):
    """Start loading the Reels tab so it is ready by the time the video has uploaded. None when it fails."""
    if not url:
        return None
    tab = None
    try:
        tab = create_background_page(browser, context)
        tab.goto(url, wait_until="commit", timeout=45000)
        return tab
    except Exception as exc:  # noqa: BLE001 - the link is a bonus; it must never fail the upload
        logger.debug("Không mở được danh sách Reels: %s", exc)
        _close_page_quietly(tab)
        return None


def _read_opened_reels_tab(tab) -> list[str] | None:
    if tab is None:
        return None
    try:
        tab.wait_for_load_state("domcontentloaded", timeout=45000)
        wait_until(lambda: tab.locator('a[href*="/reel/"]').count() > 0, 5, step=0.5, sleep_with=pump_sleep)
        return _read_reel_ids(tab)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Không đọc được danh sách Reels: %s", exc)
        return None
    finally:
        _close_page_quietly(tab)


def _snapshot_reels(browser, context, url: str) -> list[str] | None:
    """Reel ids currently on the Reels tab, read in a separate tab. None when it could not be read."""
    if not url:
        return None
    tab = None
    try:
        tab = create_background_page(browser, context)
        tab.goto(url, wait_until="domcontentloaded", timeout=45000)
        pump_sleep(5)
        return _read_reel_ids(tab)
    except Exception as exc:  # noqa: BLE001 - the link is a bonus; it must never fail the upload
        logger.debug("Không đọc được danh sách Reels: %s", exc)
        return None
    finally:
        _close_page_quietly(tab)


def _find_new_reel_url(browser, context, url: str, before: list[str] | None, progress) -> str:
    """After posting, wait for the new reel to show up on the Reels tab and return its URL."""
    if before is None or not url:
        return ""
    deadline = time.monotonic() + REEL_LOOKUP_SECONDS
    while time.monotonic() < deadline:
        after = _snapshot_reels(browser, context, url)
        found = new_reel_url(before, after or [])
        if found:
            progress(7, "Link Reel Facebook: %s", found)
            return found
        pump_sleep(REEL_LOOKUP_RELOAD_SECONDS)
    progress(7, "Chưa thấy Reel mới trong danh sách sau %s giây; bỏ qua link.", REEL_LOOKUP_SECONDS, level="warning")
    return ""


def _facebook_publish_confirmation_signal(page: Page) -> str:
    for text in FACEBOOK_PUBLISH_SUCCESS_TEXTS:
        try:
            if _has_visible_match(page.get_by_text(text, exact=False)):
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
        for index in range(min(alerts.count(), 8)):
            alert_text = alerts.nth(index).inner_text(timeout=200).strip()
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
        if composer_dialog.count() == 0 or not composer_dialog.first.is_visible():
            main_indicators = page.locator(
                '[aria-label="Ảnh/video"], [aria-label="Photo/video"], '
                '[aria-label="Tạo bài viết"], [aria-label="Create post"]'
            )
            if main_indicators.count() > 0 and main_indicators.first.is_visible():
                return 'dialog_closed="composer dismissed"'
    except Exception:
        pass

    return ""


def _wait_for_facebook_publish_confirmation(
    page: Page,
    timeout_seconds: float = 45,
) -> str:
    deadline = time.monotonic() + max(0, float(timeout_seconds))
    while True:
        signal = _facebook_publish_confirmation_signal(page)
        if signal:
            return signal
        if time.monotonic() >= deadline:
            return ""
        pump_sleep(2)


FACEBOOK_CHECKPOINT_MESSAGE = (
    "Facebook đang khoá hoặc đòi xác minh tài khoản này. Mở khoá bằng thiết bị bạn vẫn dùng rồi mới đăng lại."
)


def _raise_if_checkpoint(page) -> None:
    """Facebook moves a locked account to /checkpoint/; nothing the upload waits for will appear there."""
    if "/checkpoint/" in str(page.url):
        raise RuntimeError(FACEBOOK_CHECKPOINT_MESSAGE)


def _wait_for_upload_complete(
    page: Page,
    timeout_seconds: int = 900,
    on_progress=None,
) -> None:
    complete = page.locator(
        'div:has(> span > i[aria-label="Đã tải lên xong"]):has-text("100%"), '
        'div:has(> span > i[aria-label="Upload complete"]):has-text("100%")'
    )
    deadline = time.monotonic() + timeout_seconds
    last_log_at = 0.0
    while time.monotonic() < deadline:
        _raise_if_checkpoint(page)
        try:
            if _has_visible_match(complete):
                return
        except Exception:
            pass
        now = time.monotonic()
        if on_progress is not None and now - last_log_at >= 30:
            elapsed = int(timeout_seconds - max(0, deadline - now))
            on_progress(elapsed, timeout_seconds)
            last_log_at = now
        pump_sleep(1)
    raise TimeoutError("Facebook không báo tải video xong 100% trong thời gian chờ.")


def _wait_for_reel_safe(
    page: Page,
    timeout_seconds: int = 900,
    on_progress=None,
) -> None:
    safe_messages = page.get_by_text(
        "Thước phim của bạn an toàn để đăng!", exact=False
    ).or_(page.get_by_text("Your reel is safe to publish", exact=False))
    deadline = time.monotonic() + timeout_seconds
    last_log_at = 0.0
    while time.monotonic() < deadline:
        _raise_if_checkpoint(page)
        try:
            if _has_visible_match(safe_messages):
                return
            # Facebook does not consistently render the old "safe to publish"
            # sentence anymore. An enabled Next button is the stable UI signal
            # that the upload/processing gate has finished and the reel can move
            # to the next composer screen.
            if _has_enabled_visible_aria_button(page, ("Tiếp", "Next")):
                return
        except Exception:
            pass
        now = time.monotonic()
        if on_progress is not None and now - last_log_at >= 30:
            elapsed = int(timeout_seconds - max(0, deadline - now))
            on_progress(elapsed, timeout_seconds)
            last_log_at = now
        pump_sleep(1)
    raise TimeoutError("Facebook không xác nhận thước phim an toàn trong thời gian chờ.")


class FacebookUploader(BaseUploader):
    def upload(self, video_path: str, video: DouyinVideo, profile: dict) -> bool:
        profile_id = str(profile.get("id", "1"))
        video_id = str(video.aweme_id)
        facebook_cfg = profile.get("facebook", {})
        gemlogin_profile_id = str(
            facebook_cfg.get("gemlogin_profile_id") or profile_id
        ).strip()
        profile_url = DEFAULT_PROFILE_URL
        browser_label = browser_profile_label(gemlogin_profile_id, profile)
        started_at = time.monotonic()
        file_name = Path(video_path).name
        try:
            file_size_mb = os.path.getsize(video_path) / (1024 * 1024)
        except OSError:
            file_size_mb = 0

        def progress(step: int, message: str, *args, level: str = "info") -> None:
            getattr(logger, level)(
                f"[Đăng Facebook][Profile %s][Video %s][Bước {step}/7 · +%ds] {message}",
                profile_id,
                video_id,
                int(time.monotonic() - started_at),
                *args,
            )

        log_upload_section("Facebook", profile_id, video_id, "Bắt đầu")
        logger.info(
            "[Đăng Facebook][Profile %s][Video %s] THÔNG TIN | tệp=%s | dung lượng=%.1f MB | trình duyệt=%s",
            profile_id,
            video_id,
            file_name,
            file_size_mb,
            browser_label,
        )

        progress(1, "Kiểm tra tệp và cấu hình trang Facebook.")
        if not os.path.isfile(video_path):
            logger.error(
                "[Đăng Facebook][Profile %s][Video %s] THẤT BẠI | không tìm thấy tệp=%s",
                profile_id,
                video_id,
                video_path,
            )
            log_upload_section(
                "Facebook", profile_id, video_id, "Kết thúc", status="Thất bại", level="error"
            )
            return False

        page = None
        response_trace: dict = {}
        upload_succeeded = False
        publish_confirmation = ""
        diagnostic_recorded = False
        try:
            progress(2, "Đang kết nối Chromium %s.", browser_label)
            with connected_gemlogin_profile(
                gemlogin_profile_id,
                config.API_URL,
                profile_config=profile,
            ) as browser, ExitStack() as page_cleanup:
                progress(2, "Đã kết nối Chromium thành công.")
                if not browser.contexts:
                    raise RuntimeError("Không tìm thấy phiên trình duyệt sau khi kết nối CDP.")

                context = browser.contexts[0]
                progress(3, "Đang tạo tab nền và mở trang Facebook: %s", profile_url)
                page = create_background_page(browser, context)
                page_cleanup.callback(_close_page_quietly, page)
                live_view.watch(page, f"facebook_{profile_id}")
                page_cleanup.callback(live_view.stop)  # runs before the page closes
                response_trace = attach_response_trace(page)

                def record_failure_while_browser_is_open(exc_type, exc, _traceback):
                    # The screenshot needs the live browser, which closes when this block exits.
                    nonlocal diagnostic_recorded
                    if isinstance(exc, Exception):
                        diagnostic_recorded = True
                        record_browser_diagnostic(
                            page=page,
                            profile_id=profile_id,
                            video_id=video_id,
                            platform="facebook",
                            error=exc,
                            url=profile_url,
                            last_response=response_trace,
                        )
                    return False

                page_cleanup.push(record_failure_while_browser_is_open)

                page = goto_with_diagnostics(
                    page,
                    profile_url,
                    wait_until="domcontentloaded",
                    label="Facebook",
                    profile=profile,
                )
                _raise_if_checkpoint(page)
                progress(3, "Trang Facebook đã tải xong.")
                reels_url = reels_tab_url(page.url)
                reels_tab = _open_reels_tab(browser, context, reels_url)
                if reels_tab is not None:
                    page_cleanup.callback(_close_page_quietly, reels_tab)

                progress(4, "Đang đưa tệp video vào trình soạn Facebook Reels.")
                set_video_file_background(
                    page,
                    video_path,
                    lambda: _click_aria_button(page, ("Ảnh/video", "Photo/video"), timeout_ms=60000),
                )
                progress(4, "Facebook đã nhận tệp; đang chờ tải lên 100%%.")

                _wait_for_upload_complete(
                    page,
                    on_progress=lambda elapsed, timeout: progress(
                        4,
                        "Vẫn đang tải video (%s/%s giây).",
                        elapsed,
                        timeout,
                    ),
                )
                progress(4, "Facebook xác nhận tải video xong 100%%.")

                progress(5, "Đang chờ Facebook xử lý và kiểm tra thước phim.")
                _wait_for_reel_safe(
                    page,
                    on_progress=lambda elapsed, timeout: progress(
                        5,
                        "Vẫn đang chờ kiểm tra thước phim (%s/%s giây).",
                        elapsed,
                        timeout,
                    ),
                )
                progress(5, "Facebook cho phép chuyển sang bước tiếp theo.")

                caption_box = page.locator(
                    'div[contenteditable="true"][role="textbox"]'
                    '[aria-placeholder="Mô tả thước phim của bạn..."]:visible, '
                    'div[contenteditable="true"][role="textbox"]'
                    '[aria-placeholder="Describe your reel..."]:visible'
                ).first
                # A "Tiếp" click can be swallowed while Facebook re-renders the dialog,
                # leaving it on "Chỉnh sửa thước phim". Keep clicking until the caption box shows.
                for step in range(6):
                    if _has_visible_match(caption_box):
                        break
                    _click_aria_button(page, ("Tiếp", "Next"), timeout_ms=60000)
                    progress(6, "Đã nhấn Tiếp lần %s.", step + 1)
                    for _ in range(8):
                        pump_sleep(0.5)
                        if _has_visible_match(caption_box):
                            break
                caption_box.wait_for(state="visible", timeout=30000)
                caption_box.click()
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
                caption = _build_facebook_caption(video, profile)
                if caption:
                    page.keyboard.insert_text(caption)
                use_original = bool(
                    profile.get("_runtime_use_original_desc", False)
                    or facebook_cfg.get("use_original_desc", False)
                )
                progress(
                    6,
                    "Đã nhập mô tả (%s ký tự, nguồn=%s).",
                    len(caption),
                    "mô tả gốc" if use_original else "mô tả cấu hình",
                )

                reels_before = _read_opened_reels_tab(reels_tab)  # must be read before posting
                progress(7, "Đang tìm và nhấn nút Đăng Facebook Reels.")
                _click_aria_button(page, ("Đăng", "Post", "Publish"), timeout_ms=60000)
                progress(7, "Đã nhấn Đăng; đang xử lý hộp thoại sau đăng.")
                dismissed_later_prompt = _click_visible_text_button(
                    page,
                    ("Lúc khác", "Not now", "Maybe later"),
                    timeout_ms=1500,
                    required=False,
                )
                if dismissed_later_prompt:
                    progress(7, "Đã đóng lời nhắc bằng nút Lúc khác.")
                else:
                    progress(7, "Facebook không hiện lời nhắc Lúc khác; tiếp tục xác nhận.")
                publish_confirmation = _wait_for_facebook_publish_confirmation(page)
                if publish_confirmation:
                    progress(7, "Facebook đã xác nhận đăng (%s).", publish_confirmation)
                    post_url = _find_new_reel_url(browser, context, reels_url, reels_before, progress)
                    if post_url:
                        profile[POST_URL_KEY] = post_url
                else:
                    progress(
                        7,
                        "Không đọc được thông báo xác nhận sau 45 giây; lệnh Đăng đã được gửi.",
                        level="warning",
                    )
                    record_browser_diagnostic(
                        page=page,
                        profile_id=profile_id,
                        video_id=video_id,
                        platform="facebook",
                        error=RuntimeError("Facebook không xác nhận đăng trong 45 giây."),
                        url=profile_url,
                        last_response=response_trace,
                    )
                upload_succeeded = True

        except Exception as exc:
            profile[UPLOAD_ERROR_KEY] = str(exc)
            logger.exception(
                "[Đăng Facebook][Profile %s][Video %s] THẤT BẠI sau %.1f giây | lỗi=%s",
                profile_id,
                video_id,
                time.monotonic() - started_at,
                exc,
            )
            if not diagnostic_recorded:
                record_browser_diagnostic(
                    page=page,
                    profile_id=profile_id,
                    video_id=str(video.aweme_id),
                    platform="facebook",
                    error=exc,
                    url=profile_url,
                    last_response=response_trace,
                )
        finally:
            if page is not None:
                _close_page_quietly(page)

        if upload_succeeded and publish_confirmation:
            logger.info(
                "[Đăng Facebook][Profile %s][Video %s] HOÀN TẤT THÀNH CÔNG sau %.1f giây | xác nhận=%s",
                profile_id,
                video_id,
                time.monotonic() - started_at,
                publish_confirmation,
            )
        elif upload_succeeded:
            logger.warning(
                "[Đăng Facebook][Profile %s][Video %s] HOÀN TẤT GỬI ĐĂNG sau %.1f giây | chưa đọc được xác nhận hiển thị từ Facebook.",
                profile_id,
                video_id,
                time.monotonic() - started_at,
            )
        log_upload_section(
            "Facebook",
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
                "Facebook đã nhận thao tác Đăng nhưng không xác nhận trong 45 giây; "
                "chưa thể kết luận video đã được đăng."
            )
        return upload_succeeded
