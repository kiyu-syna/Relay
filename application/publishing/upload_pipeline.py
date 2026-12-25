from datetime import datetime, timedelta
from core.account_alerts import (
    AccountVerificationRequired, account_activity, classify_issue, clear_account_issue,
    report_account_issue, require_verified_account, verification_hold,
)
from application.engagement.first_comment import queue_first_comment
import asyncio
import gc
import inspect
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from profile_automation.uploaders.tiktok_uploader import TikTokUploader
from profile_automation.uploaders.facebook_uploader import FacebookUploader
from profile_automation.uploaders.youtube_uploader import YouTubeUploader
from profile_automation.uploaders.x_uploader import XUploader
from profile_automation.uploaders.instagram_uploader import InstagramUploader
from profile_automation.uploaders.threads_uploader import ThreadsUploader
from application.workflows.video_job_store import VideoJobStore
from profile_automation.uploaders.base_uploader import (
    POST_URL_KEY,
    UPLOAD_ERROR_KEY,
    DailyCapReached,
    UploadLimitReached,
    UploadSkipped,
    UploadUnconfirmed,
)
from profile_automation.uploaders.platform_pause import (
    DEFAULT_PAUSE_SECONDS,
    REST_KINDS,
    end_rest,
    pause_platform,
    pause_status,
    rest_after_warning,
)
from profile_automation.uploaders.upload_cooldown import (
    interval_seconds,
    jittered_interval,
    record_upload,
    remaining_cooldown,
    wait_for_cooldown,
)
from profile_automation.watchers.douyin_video import DouyinVideo
from core.utils import logger
from profile_automation.uploaders.upload_log import log_video_banner, log_video_summary
from services.browser import async_wait, shared_browser_pump
from services.browser.async_browser import AsyncBrowserHub
from services.browser.profile_browser_lock import profile_browser_lock
from services.integrations.diagnostic_artifact_service import record_failure_once
from services.browser.driver_watchdog import DriverExited
from services.runtime.workload_coordinator import WorkloadCancelled, workload_slot


# A profile publishes to its platforms concurrently: most of the time is spent waiting
# on the platforms' own content checks, not on this machine. Starts are staggered so the
# profile's browser is opened once before the other uploaders attach to it.
MAX_PARALLEL_PLATFORMS = 6
PLATFORM_LABELS = {"tiktok": "TikTok", "facebook": "Facebook", "youtube": "YouTube", "x": "X", "instagram": "Instagram", "threads": "Threads"}
PLATFORM_START_STAGGER_SECONDS = 3.0


def enabled_platform_names(profile: dict, source_platform: str = "") -> list[str]:
    """Return enabled destinations, excluding the video's source platform."""
    enabled = []
    if profile.get("tiktok", {}).get("enabled", True):
        enabled.append("tiktok")
    if profile.get("facebook", {}).get("enabled", False):
        enabled.append("facebook")
    if profile.get("youtube", {}).get("enabled", False):
        enabled.append("youtube")
    if profile.get("x", {}).get("enabled", False):
        enabled.append("x")
    if profile.get("instagram", {}).get("enabled", False):
        enabled.append("instagram")
    if profile.get("threads", {}).get("enabled", False):
        enabled.append("threads")
    normalized_source = str(source_platform or "").strip().casefold()
    return [platform for platform in enabled if platform != normalized_source]


def all_enabled_uploads_succeeded(
    results: dict,
    profile: dict,
    source_platform: str = "",
) -> bool:
    enabled = enabled_platform_names(profile, source_platform)
    return bool(enabled) and all(
        results.get(platform, False) is True or results.get(platform) == "skipped"
        for platform in enabled
    )


def _daily_cap_reached(profile: dict, platform: str, *, now: datetime | None = None, store=None):
    """A DailyCapReached error when the profile already posted its daily cap to ``platform``."""
    try:
        cap = int((profile.get(platform) or {}).get("daily_limit") or 0)
    except (TypeError, ValueError):
        return None
    if cap <= 0:
        return None
    current = now or datetime.now()
    midnight = current.replace(hour=0, minute=0, second=0, microsecond=0)
    published = (store or VideoJobStore()).count_platform_successes(
        str(profile.get("id") or ""), platform, midnight.isoformat(timespec="seconds")
    )
    if published < cap:
        return None
    seconds_left = (midnight + timedelta(days=1) - current).total_seconds()
    names = PLATFORM_LABELS
    return DailyCapReached(
        f"Hôm nay đã đăng {published}/{cap} video lên {names.get(platform, platform)}; "
        "tiếp tục từ 00:00 ngày mai (hoặc tăng giới hạn trong cài đặt hồ sơ).",
        resume_after_seconds=seconds_left + 60,
    )


def _call_uploader(uploader, video_path, video, profile, should_cancel=None):
    """Run one uploader to the end from a plain thread (its own event loop for an async one).

    The pipeline itself runs every platform on one shared loop (see ``UploadPipeline.run``); this is for the
    callers that publish to a single platform, such as the profile test upload.
    """
    if not inspect.iscoroutinefunction(uploader.upload):
        return uploader.upload(video_path, video, profile)

    async def run():
        async_wait.set_cancel_check(should_cancel)
        async with AsyncBrowserHub():
            return await uploader.upload(video_path, video, profile)

    return _run_coroutine(run())


def _run_coroutine(coroutine):
    """``asyncio.run`` that also works when the calling thread already has a running loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="publish-loop") as pool:
        return pool.submit(asyncio.run, coroutine).result()


async def _run_uploader(uploader, video_path, video, profile, should_cancel):
    """One platform's upload on the shared loop: async uploaders run as a task, older sync ones in a thread."""
    if inspect.iscoroutinefunction(uploader.upload):
        async_wait.set_cancel_check(should_cancel)
        return await uploader.upload(video_path, video, profile)

    def blocking():
        shared_browser_pump.set_cancel_check(should_cancel)
        try:
            return uploader.upload(video_path, video, profile)
        finally:
            shared_browser_pump.set_cancel_check(None)

    return await asyncio.to_thread(blocking)


async def _thread_call(function, should_cancel, *args, **kwargs):
    """A blocking helper (cooldown wait, file locks) off the event loop, still stoppable by the job's cancel check."""

    def blocking():
        shared_browser_pump.set_cancel_check(should_cancel)
        try:
            return function(*args, **kwargs)
        finally:
            shared_browser_pump.set_cancel_check(None)

    return await asyncio.to_thread(blocking)


async def _sleep_unless_cancelled(seconds: float, cancel_event) -> bool:
    """Sleep without blocking the loop; True when ``cancel_event`` was set meanwhile."""
    deadline = time.monotonic() + seconds
    while True:
        if cancel_event is not None and cancel_event.is_set():
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        await asyncio.sleep(min(0.2, remaining))


@asynccontextmanager
async def _async_workload_slot(**kwargs):
    """``workload_slot`` for the event loop: waiting for a free slot happens in a thread."""
    manager = workload_slot(**kwargs)
    entering = asyncio.ensure_future(asyncio.to_thread(manager.__enter__))
    try:
        token = await asyncio.shield(entering)
    except asyncio.CancelledError:
        # Cancelled while queued: give the slot back as soon as the thread gets it, so it is never leaked.
        entering.add_done_callback(
            lambda future: None if future.cancelled() or future.exception() else manager.__exit__(None, None, None)
        )
        raise
    try:
        yield token
    finally:
        manager.__exit__(None, None, None)


class UploadPipeline:
    def __init__(self):
        self.tiktok_uploader = TikTokUploader()
        self.facebook_uploader = FacebookUploader()
        self.youtube_uploader = YouTubeUploader()
        self.x_uploader = XUploader()
        self.instagram_uploader = InstagramUploader()
        self.threads_uploader = ThreadsUploader()

    def run(
        self,
        video_path: str,
        video: DouyinVideo,
        profile: dict,
        successful_platforms=None,
        on_platform_status=None,
        priority: int = 100,
        cancel_event=None,
        should_cancel=None,
        source_platform: str = "",
    ) -> dict:
        results = {}
        successful_platforms = set(successful_platforms or ())
        profile["_workload_priority"] = int(priority)
        profile["_runtime_cancel_event"] = cancel_event
        uploaders = {
            "tiktok": self.tiktok_uploader,
            "facebook": self.facebook_uploader,
            "youtube": self.youtube_uploader,
            "x": self.x_uploader,
            "instagram": self.instagram_uploader,
            "threads": self.threads_uploader,
        }

        pending = []
        for platform in enabled_platform_names(profile, source_platform):
            if should_cancel and should_cancel():
                logger.info(
                    "[Tiến trình đăng] Video %s đã bị hủy trước khi đăng lên %s.",
                    video.aweme_id,
                    platform,
                )
                break
            if platform in successful_platforms:
                results[platform] = True
                logger.info(
                    "[Tiến trình đăng] Bỏ qua %s cho video %s vì đã đăng thành công trước đó.",
                    platform,
                    video.aweme_id,
                )
                continue
            pending.append(platform)

        status_lock = threading.Lock()
        outcomes: dict[str, tuple[str, float, str]] = {}
        run_started = time.monotonic()
        platform_labels = PLATFORM_LABELS
        if pending:
            log_video_banner(
                str(profile.get("id") or ""),
                str(video.aweme_id),
                [platform_labels[name] for name in pending],
            )

        def record(platform, status, started, reason=""):
            outcomes[platform] = (status, time.monotonic() - started, reason)

        def rest_if_warned(platform, message):
            """A check or a lock: leave the account alone for a while. Returns the message with until when."""
            kind = classify_issue(message)
            if kind not in REST_KINDS:
                return message
            until = datetime.fromtimestamp(rest_after_warning(str(profile.get("id") or ""), platform, message, kind=kind))
            return f"{message} Relay cho tài khoản này nghỉ đến {until:%H:%M %d/%m}."

        def report(platform, status, message="", post_url=""):
            # Signed out, a check or a lock: tell the person once; a post that went through clears it.
            if status == "failed" and message:
                report_account_issue(profile.get("id"), platform, "publish", message)
            elif status == "success":
                clear_account_issue(profile.get("id"), platform, areas=("publish", "login_check"))
                end_rest(str(profile.get("id") or ""), platform, forget=True)
                queue_first_comment(profile, platform, post_url, video_id=str(video.aweme_id))
            if status in {"success", "failed", "waiting_verification"}:
                account_activity(profile, platform, "publish", video.aweme_id,
                                 action="deferred" if status == "waiting_verification" else status)
            if on_platform_status:
                with status_lock:
                    if post_url:
                        on_platform_status(platform, status, message, post_url=post_url)
                    else:
                        on_platform_status(platform, status, message)

        async def publish(platform, delay):
            if delay:
                interrupted = await _sleep_unless_cancelled(delay, cancel_event)
                if interrupted:
                    report(platform, "pending")
                    raise WorkloadCancelled("Đã hủy trước khi đăng.")
            platform_profile = dict(profile)  # uploaders must not share mutable state
            started = time.monotonic()
            started_wall = time.time()

            def log_failure(reason):
                try:
                    record_failure_once(
                        profile_id=str(profile.get("id") or ""),
                        video_id=str(video.aweme_id),
                        platform=platform,
                        error=reason,
                        since=started_wall,
                    )
                except Exception:
                    logger.exception("Không ghi được lịch sử lỗi cho %s", platform)

            # A job cancelled while this platform is mid-upload stops at the next wait instead of finishing the post.
            async_wait.set_cancel_check(should_cancel)
            try:
                require_verified_account(profile.get("id"), platform)
                paused_for, paused_reason = await asyncio.to_thread(pause_status, str(profile.get("id") or ""), platform)
                if paused_for > 0:
                    raise UploadLimitReached(
                        f"{platform_labels[platform]} đang tạm dừng cho hồ sơ này, còn khoảng "
                        f"{int(paused_for // 3600) + 1} giờ. {paused_reason}".strip()
                    )
                daily_cap = await asyncio.to_thread(_daily_cap_reached, profile, platform)
                if daily_cap is not None:
                    raise daily_cap
                async with _async_workload_slot(
                    resource="upload",
                    profile_id=str(profile.get("id") or ""),
                    video_id=str(video.aweme_id),
                    platform=platform,
                    priority=priority,
                    cancel_event=cancel_event,
                ):
                    require_verified_account(profile.get("id"), platform)
                    account_activity(profile, platform, "publish", video.aweme_id)
                    report(platform, "uploading")
                    succeeded = bool(
                        await _run_uploader(uploaders[platform], video_path, video, platform_profile, should_cancel)
                    )
                if succeeded is True and platform != "tiktok":  # TikTok records its own upload
                    await asyncio.to_thread(record_upload, platform, str(profile.get("id") or "1"))
                post_url = str(platform_profile.get(POST_URL_KEY) or "") if succeeded else ""
                if post_url:
                    logger.info("[Tiến trình đăng] Link bài đăng %s: %s", platform, post_url)
                failure = "" if succeeded else str(
                    platform_profile.get(UPLOAD_ERROR_KEY) or "Uploader trả về thất bại."
                ).strip().split("\n")[0][:300]
                if failure:
                    failure = rest_if_warned(platform, failure)
                report(
                    platform,
                    "success" if succeeded else "failed",
                    failure,
                    post_url=post_url,
                )
                if not succeeded:
                    log_failure(failure)
                record(
                    platform,
                    "thành công" if succeeded else "thất bại",
                    started,
                    failure,
                )
                return succeeded
            except AccountVerificationRequired as exc:
                report(platform, "waiting_verification", str(exc))
                record(platform, "chờ xác minh", started, str(exc))
                return "waiting_verification"
            except UploadSkipped as exc:
                reason = str(exc)
                logger.warning(
                    "[Tiến trình đăng] Bỏ qua %s cho video %s: %s",
                    platform,
                    video.aweme_id,
                    reason,
                )
                report(platform, "skipped", reason)
                record(platform, "bỏ qua", started, reason)
                return "skipped"
            except UploadLimitReached as exc:
                reason = str(exc)
                if pause_status(str(profile.get("id") or ""), platform)[0] <= 0:
                    pause_platform(
                        str(profile.get("id") or ""),
                        platform,
                        seconds=getattr(exc, "resume_after_seconds", DEFAULT_PAUSE_SECONDS),
                        reason=reason,
                    )
                logger.warning(
                    "[Tiến trình đăng] %s đã đạt giới hạn đăng, tạm dừng cho hồ sơ %s: %s",
                    platform,
                    profile.get("id"),
                    reason,
                )
                report(platform, "failed", reason)
                log_failure(reason)
                record(platform, "chưa xác nhận", started, reason)
                return False
            except UploadUnconfirmed as exc:
                reason = str(exc)
                logger.warning(
                    "[Tiến trình đăng] %s chưa xác nhận đăng video %s: %s",
                    platform,
                    video.aweme_id,
                    reason,
                )
                report(platform, "failed", reason)
                log_failure(reason)
                record(platform, "chưa xác nhận", started, reason)
                return False
            except DriverExited:
                # The browser driver of this platform died. Whether the post went out is unknown, so it is "unconfirmed".
                reason = (
                    "Trình điều khiển trình duyệt dừng đột ngột khi đang đăng. "
                    "Hãy kiểm tra trên nền tảng xem video đã lên chưa trước khi thử lại."
                )
                logger.error("[Tiến trình đăng] %s: %s", platform, reason)
                report(platform, "failed", reason)
                log_failure(reason)
                record(platform, "chưa xác nhận", started, reason)
                return False
            except WorkloadCancelled:
                report(platform, "pending")
                record(platform, "đã hủy", started)
                raise
            except Exception as e:
                logger.error(f"[Tiến trình đăng] Lỗi đăng lên {platform}: {e}")
                reason = rest_if_warned(platform, str(e))
                report(platform, "failed", reason)
                log_failure(reason)
                record(platform, "thất bại", started, reason)
                return False
            finally:
                async_wait.set_cancel_check(None)
                gc.collect()

        cancelled = None
        if pending:

            async def able():
                """The platforms that can post at all: a paused or capped one fails at once and is not waited for."""
                found = []
                for platform in pending:
                    if verification_hold(profile.get("id"), platform):
                        continue
                    paused = await asyncio.to_thread(pause_status, str(profile.get("id") or ""), platform)
                    if paused[0] <= 0 and await asyncio.to_thread(_daily_cap_reached, profile, platform) is None:
                        found.append(platform)
                return found

            async def keep_gaps():
                """Wait until every platform of this video is far enough from its last post."""
                account = str(profile.get("id") or "1")
                for platform in await able():
                    gap = interval_seconds(profile, platform)
                    if not profile.get("_runtime_paced"):  # the schedule already added its random extra
                        gap = jittered_interval(gap)
                    left = await asyncio.to_thread(remaining_cooldown, platform, account, gap) if gap > 0 else 0
                    if left <= 0:
                        continue
                    report(platform, "waiting_cooldown", f"Chờ giãn cách {platform_labels[platform]} {int(left // 60) + 1} phút...")
                    try:
                        await _thread_call(wait_for_cooldown, should_cancel, platform, account, gap, cancel_event=cancel_event)
                    except WorkloadCancelled:
                        report(platform, "pending")
                        raise

            async def publish_everywhere():
                # One browser per profile, shared by every platform task of this run. A sign-in check or scan that
                # has the profile right now is short: wait for it instead of fighting over the same browser.
                browser_lock = profile_browser_lock(profile.get("id"))
                await keep_gaps()  # before the lock: a gap of an hour must not keep the browser from everything else
                while True:
                    if not browser_lock.acquire(blocking=False):
                        logger.info(
                            "[Tiến trình đăng][Profile %s] Trình duyệt đang được dùng cho việc khác; chờ xong rồi đăng.",
                            profile.get("id"),
                        )
                        await asyncio.to_thread(browser_lock.acquire)
                    # Another video of this profile may have gone out while this one waited for the browser.
                    account = str(profile.get("id") or "1")
                    try:
                        too_soon = any(remaining_cooldown(p, account, interval_seconds(profile, p)) > 0 for p in await able())
                    except BaseException:
                        browser_lock.release()
                        raise
                    if not too_soon:
                        break
                    browser_lock.release()
                    await keep_gaps()
                try:
                    async with AsyncBrowserHub():
                        tasks = {
                            platform: asyncio.ensure_future(publish(platform, index * PLATFORM_START_STAGGER_SECONDS))
                            for index, platform in enumerate(pending)
                        }
                        done = await asyncio.gather(*tasks.values(), return_exceptions=True)
                finally:
                    browser_lock.release()
                return dict(zip(tasks, done))

            for platform, outcome in _run_coroutine(publish_everywhere()).items():
                if isinstance(outcome, WorkloadCancelled):
                    cancelled = cancelled or outcome
                elif isinstance(outcome, BaseException):
                    logger.error("[Tiến trình đăng] Lỗi không lường trước khi đăng lên %s: %s", platform, outcome)
                    results[platform] = False
                else:
                    results[platform] = outcome
        if pending:
            failed = any(status in ("thất bại", "chưa xác nhận") for status, _s, _r in outcomes.values())
            log_video_summary(
                str(profile.get("id") or ""),
                str(video.aweme_id),
                time.monotonic() - run_started,
                [
                    (platform_labels[name], *outcomes[name])
                    for name in pending
                    if name in outcomes
                ],
                level="warning" if failed or cancelled is not None else "info",
            )
        if cancelled is not None:
            raise cancelled

        return results
