from datetime import datetime, timedelta
import gc
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from profile_automation.uploaders.tiktok_uploader import TikTokUploader
from profile_automation.uploaders.facebook_uploader import FacebookUploader
from profile_automation.uploaders.youtube_uploader import YouTubeUploader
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
    pause_platform,
    pause_status,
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
from services.browser import shared_browser_pump
from services.account.license_service import license_service
from services.integrations.diagnostic_artifact_service import record_failure_once
from services.browser.driver_watchdog import DriverExited
from services.runtime.workload_coordinator import WorkloadCancelled, workload_slot


# A profile publishes to its platforms concurrently: most of the time is spent waiting
# on the platforms' own content checks, not on this machine. Starts are staggered so the
# profile's browser is opened once before the other uploaders attach to it.
MAX_PARALLEL_PLATFORMS = 3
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
    names = {"tiktok": "TikTok", "facebook": "Facebook", "youtube": "YouTube"}
    return DailyCapReached(
        f"Hôm nay đã đăng {published}/{cap} video lên {names.get(platform, platform)}; "
        "tiếp tục từ 00:00 ngày mai (hoặc tăng giới hạn trong cài đặt hồ sơ).",
        resume_after_seconds=seconds_left + 60,
    )


class UploadPipeline:
    def __init__(self):
        self.tiktok_uploader = TikTokUploader()
        self.facebook_uploader = FacebookUploader()
        self.youtube_uploader = YouTubeUploader()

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
        platform_labels = {"tiktok": "TikTok", "facebook": "Facebook", "youtube": "YouTube"}
        if pending:
            log_video_banner(
                str(profile.get("id") or ""),
                str(video.aweme_id),
                [platform_labels[name] for name in pending],
            )

        def record(platform, status, started, reason=""):
            outcomes[platform] = (status, time.monotonic() - started, reason)

        def report(platform, status, message="", post_url=""):
            if on_platform_status:
                with status_lock:
                    if post_url:
                        on_platform_status(platform, status, message, post_url=post_url)
                    else:
                        on_platform_status(platform, status, message)

        def publish(platform, delay):
            if delay:
                if cancel_event is not None:
                    interrupted = cancel_event.wait(delay)
                else:
                    time.sleep(delay)
                    interrupted = False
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
            shared_browser_pump.set_cancel_check(should_cancel)
            try:
                license_service.ensure_can_publish()
                paused_for, paused_reason = pause_status(str(profile.get("id") or ""), platform)
                if paused_for > 0:
                    raise UploadLimitReached(
                        f"{platform_labels[platform]} đang tạm dừng cho hồ sơ này, còn khoảng "
                        f"{int(paused_for // 3600) + 1} giờ. {paused_reason}".strip()
                    )
                daily_cap = _daily_cap_reached(profile, platform)
                if daily_cap is not None:
                    raise daily_cap
                min_interval_sec = jittered_interval(interval_seconds(profile, platform))
                if min_interval_sec > 0:
                    account_key = str(profile.get("id") or "1")
                    rem = remaining_cooldown(platform, account_key, min_interval_sec)
                    if rem > 0:
                        report(
                            platform,
                            "waiting_cooldown",
                            f"Chờ giãn cách {platform_labels[platform]} {int(rem // 60) + 1} phút...",
                        )
                        wait_for_cooldown(
                            platform,
                            account_key,
                            min_interval_sec,
                            cancel_event=cancel_event,
                        )

                with workload_slot(
                    "upload",
                    profile_id=str(profile.get("id") or ""),
                    video_id=str(video.aweme_id),
                    platform=platform,
                    priority=priority,
                    cancel_event=cancel_event,
                ):
                    report(platform, "uploading")
                    succeeded = bool(uploaders[platform].upload(video_path, video, platform_profile))
                if succeeded is True and platform != "tiktok":  # TikTok records its own upload
                    record_upload(platform, str(profile.get("id") or "1"))
                post_url = str(platform_profile.get(POST_URL_KEY) or "") if succeeded else ""
                if post_url:
                    logger.info("[Tiến trình đăng] Link bài đăng %s: %s", platform, post_url)
                failure = "" if succeeded else str(
                    platform_profile.get(UPLOAD_ERROR_KEY) or "Uploader trả về thất bại."
                ).strip().split("\n")[0][:300]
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
                report(platform, "failed", str(e))
                log_failure(str(e))
                record(platform, "thất bại", started, str(e))
                return False
            finally:
                shared_browser_pump.set_cancel_check(None)
                gc.collect()

        cancelled = None
        if pending:
            workers = max(1, min(MAX_PARALLEL_PLATFORMS, len(pending)))
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="publish") as pool:
                futures = {
                    platform: pool.submit(publish, platform, index * PLATFORM_START_STAGGER_SECONDS)
                    for index, platform in enumerate(pending)
                }
                for platform, future in futures.items():
                    try:
                        results[platform] = future.result()
                    except WorkloadCancelled as exc:
                        cancelled = cancelled or exc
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
