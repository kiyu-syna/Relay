from __future__ import annotations

import os
import shutil
import threading
import time
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from core.account_alerts import AccountVerificationRequired, job_verification_hold, verification_message
from core.utils import logger
from application.publishing.posting_pace import PostingPace
from application.workflows.profile_worker import ProfileWorker, get_tracking_download_path
from application.publishing.upload_pipeline import enabled_platform_names
from application.workflows.video_job_store import VideoJobStore
from profile_automation.watchers.douyin_video import DouyinVideo
from profile_automation.uploaders.photo_post import PHOTO_PLATFORMS, validate_photos
from application.tracking.profile_management_service import ProfileManagementService


ALLOWED_VIDEO_SUFFIXES = {".mp4", ".m4v", ".mov", ".webm"}
EXTENSION_SOURCE_KEY = "dyna_browser_extension"
EXTENSION_SOURCE_LABEL = "Trình duyệt Douyin"
LOCAL_SOURCE_KEY = "dyna_local_publish"
LOCAL_SOURCE_LABEL = "Publish Center"
INGEST_SOURCE_KEYS = {EXTENSION_SOURCE_KEY, LOCAL_SOURCE_KEY}
SUPPORTED_PLATFORMS = ("tiktok", "youtube", "facebook", "x", "instagram", "threads")


@dataclass(frozen=True)
class ExtensionUploadRequest:
    profile_id: str
    video_id: str
    file_path: str
    source_url: str = ""
    description: str = ""
    create_time: int = 0
    duration_ms: int = 0
    like_count: int = 0
    play_count: int = 0
    author_uid: str = ""
    author_nickname: str = ""
    download_url: str = ""
    download_id: int = 0
    source_key: str = EXTENSION_SOURCE_KEY
    source_label: str = EXTENSION_SOURCE_LABEL
    platforms: tuple[str, ...] = ()
    use_supplied_caption: bool = False
    scheduled_at: str = ""
    cover_path: str = ""
    youtube_title: str = ""
    batch_id: str = ""
    batch_name: str = ""
    youtube_video_type: str = ""
    hold: bool = False  # keep the video in the queue without a time; nothing is published
    image_paths: tuple[str, ...] = ()  # a photo post: its pictures in order (file_path is the first)


class _ExtensionMonitor:
    """ProfileWorker callback target for a manually selected browser video."""

    @staticmethod
    def mark_processed(_video: DouyinVideo) -> None:
        return None

    @staticmethod
    def mark_ignored(_video: DouyinVideo) -> None:
        return None


class ExtensionUploadService:
    """Imports completed Chrome downloads and runs the normal Relay upload pipeline."""

    def __init__(
        self,
        jobs: VideoJobStore | None = None,
        profiles: ProfileManagementService | None = None,
        pace: PostingPace | None = None,
    ) -> None:
        self.jobs = jobs or VideoJobStore()
        self.profiles = profiles or ProfileManagementService()
        self.pace = pace  # None: every video starts at once
        self._lock = threading.RLock()
        self._threads: dict[str, threading.Thread] = {}

    @staticmethod
    def _job_key(profile_id: str, video_id: str) -> str:
        return VideoJobStore.job_key(profile_id, video_id)

    @staticmethod
    def _validate_source_url(source_url: str) -> str:
        value = str(source_url or "").strip()
        if not value:
            return ""
        parsed = urlparse(value)
        hostname = str(parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or not (
            hostname == "douyin.com" or hostname.endswith(".douyin.com")
        ):
            raise ValueError("Link nguồn phải là một trang Douyin hợp lệ.")
        return value

    @staticmethod
    def _validate_file_path(file_path: str) -> Path:
        raw_path = str(file_path or "").strip()
        if not raw_path:
            raise ValueError("Extension chưa gửi đường dẫn file video.")
        path = Path(raw_path).expanduser()
        if not path.is_absolute():
            raise ValueError("Đường dẫn video từ extension phải là đường dẫn tuyệt đối.")
        try:
            resolved = path.resolve(strict=True)
        except OSError as exc:
            raise FileNotFoundError(f"Không tìm thấy file Chrome đã tải: {path}") from exc
        if not resolved.is_file():
            raise FileNotFoundError(f"File Chrome đã tải không tồn tại: {resolved}")
        if resolved.suffix.lower() not in ALLOWED_VIDEO_SUFFIXES:
            raise ValueError(f"Định dạng file không được hỗ trợ: {resolved.suffix or '(không có đuôi)'}")
        if resolved.stat().st_size <= 0:
            raise ValueError("File Chrome đã tải đang rỗng.")
        return resolved

    @staticmethod
    def _video_from_request(request: ExtensionUploadRequest) -> DouyinVideo:
        source_url = ExtensionUploadService._validate_source_url(request.source_url)
        return DouyinVideo(
            aweme_id=str(request.video_id),
            share_url=source_url or f"https://www.douyin.com/video/{request.video_id}",
            desc=str(request.description or ""),
            create_time=max(0, int(request.create_time or time.time())),
            duration_ms=max(0, int(request.duration_ms or 0)),
            like_count=max(0, int(request.like_count or 0)),
            play_count=max(0, int(request.play_count or 0)),
            author_uid=str(request.author_uid or ""),
            author_nickname=str(request.author_nickname or ""),
            download_url=str(request.download_url or ""),
            download_urls=[str(request.download_url)] if request.download_url else [],
        )

    def list_profiles(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        if not self.profiles.profile_dir.exists():
            return rows
        for path in sorted(self.profiles.profile_dir.glob("profile_*.json")):
            profile_id = path.stem.removeprefix("profile_")
            try:
                profile = self.profiles.load(profile_id)
            except Exception as exc:
                logger.warning("Không thể đọc Profile %s cho tiện ích mở rộng: %s", profile_id, exc)
                continue
            platforms = {
                key: bool((profile.get(key) or {}).get("enabled", False))
                for key in SUPPORTED_PLATFORMS
            }
            enabled = bool(profile.get("enabled", True))
            available = enabled and any(platforms.values())
            reason = ""
            if not enabled:
                reason = "Profile đang bị tắt."
            elif not any(platforms.values()):
                reason = "Profile chưa bật nền tảng đăng nào."
            rows.append(
                {
                    "id": str(profile_id),
                    "name": str(profile.get("name") or f"Profile {profile_id}"),
                    "avatar": str(profile.get("avatar") or ""),
                    "enabled": enabled,
                    "available": available,
                    "platforms": platforms,
                    "youtube_video_type": str((profile.get("youtube") or {}).get("video_type") or "shorts"),
                    "reason": reason,
                }
            )
        return rows

    @staticmethod
    def _profile_for_platforms(
        profile: dict[str, Any],
        selected_platforms: tuple[str, ...] | list[str],
    ) -> dict[str, Any]:
        requested = tuple(dict.fromkeys(str(item).strip().lower() for item in selected_platforms if str(item).strip()))
        if not requested:
            return profile
        unknown = [item for item in requested if item not in SUPPORTED_PLATFORMS]
        if unknown:
            raise ValueError(f"Nền tảng không được hỗ trợ: {', '.join(unknown)}")
        unavailable = [
            item
            for item in requested
            if not bool((profile.get(item) or {}).get("enabled", False))
        ]
        if unavailable:
            raise ValueError(
                "Profile chưa bật nền tảng: " + ", ".join(unavailable)
            )
        scoped = deepcopy(profile)
        for platform in SUPPORTED_PLATFORMS:
            scoped.setdefault(platform, {})["enabled"] = platform in requested
        return scoped

    @staticmethod
    def _with_youtube_video_type(profile: dict[str, Any], video_type: str) -> dict[str, Any]:
        if not video_type:
            return profile
        if video_type not in {"shorts", "regular"}:
            raise ValueError("Kiểu video YouTube không hợp lệ.")
        scoped = deepcopy(profile)
        scoped.setdefault("youtube", {})["video_type"] = video_type
        return scoped

    def submit(self, request: ExtensionUploadRequest) -> dict[str, Any]:
        profile_id = self.profiles.normalize_profile_id(request.profile_id)
        video_id = str(request.video_id or "").strip()
        if not video_id:
            raise ValueError("Thiếu ID video Douyin.")
        images = validate_photos(request.image_paths) if request.image_paths else []
        source_path = images[0] if images else self._validate_file_path(request.file_path)
        profile = self.profiles.load(profile_id)
        if not bool(profile.get("enabled", True)):
            raise ValueError(f"Profile {profile_id} đang bị tắt.")
        profile = self._profile_for_platforms(profile, request.platforms)
        profile = self._with_youtube_video_type(profile, request.youtube_video_type)
        if not enabled_platform_names(profile):
            raise ValueError(f"Profile {profile_id} chưa bật nền tảng đăng video nào.")
        if images and set(enabled_platform_names(profile)) - set(PHOTO_PLATFORMS):
            raise ValueError("Bài ảnh chỉ đăng được lên Facebook, Instagram và Threads.")

        video = self._video_from_request(request)
        source = {
            "source_key": str(request.source_key or EXTENSION_SOURCE_KEY),
            "target_sec_uid": str(request.author_uid or "extension"),
            "target_display_name": str(request.source_label or EXTENSION_SOURCE_LABEL),
            "enabled": True,
        }
        worker = ProfileWorker(profile)
        worker.job_store = self.jobs
        job = worker.register_video(video, source)
        status = str(job.get("status") or "")
        if status == "completed":
            return {"accepted": False, "duplicate": True, "job": job}
        if status in {"cancelled", "ignored"}:
            raise ValueError(f"Video này đã có trạng thái {status}; hãy xử lý lại từ Relay.")
        if bool(job.get("active")):
            return {"accepted": False, "duplicate": True, "job": job}
        if request.batch_id or request.batch_name:
            self.jobs.set_batch(
                profile_id,
                video_id,
                batch_id=request.batch_id,
                batch_name=request.batch_name,
            )
        if request.cover_path:
            self.jobs.set_cover(profile_id, video_id, request.cover_path)
        if request.youtube_title:
            self.jobs.set_youtube_title(profile_id, video_id, request.youtube_title)
        if request.youtube_video_type:
            self.jobs.set_youtube_video_type(profile_id, video_id, request.youtube_video_type)
        if request.use_supplied_caption:
            self.jobs.set_caption(profile_id, video_id, request.description)
            job = self.jobs.get_job(profile_id, video_id) or job

        key = self._job_key(profile_id, video_id)
        with self._lock:
            running = self._threads.get(key)
            if running and running.is_alive():
                return {"accepted": False, "duplicate": True, "job": self.jobs.get_job(profile_id, video_id)}
            self.jobs.set_status(profile_id, video_id, "importing")
            try:
                if images:
                    self._copy_images(profile_id, video_id, images, profile.get("save_dir"))
                else:
                    self._copy_into_managed_storage(
                        profile_id, video_id, source_path, profile.get("save_dir")
                    )
            except Exception as exc:
                self.jobs.set_status(
                    profile_id,
                    video_id,
                    "failed_download",
                    error=f"Nhận file video thất bại: {exc}",
                )
                raise RuntimeError(f"Relay không thể nhận file video: {exc}") from exc
            if request.scheduled_at:
                self.jobs.set_schedule(profile_id, video_id, request.scheduled_at)
            elif request.hold:
                self.jobs.clear_schedule(profile_id, video_id)
            else:
                self._start_processing(profile_id, profile, video, source, source_path)
        return {"accepted": True, "duplicate": False, "job": self.jobs.get_job(profile_id, video_id)}

    def get_job(self, profile_id: str, video_id: str) -> dict[str, Any] | None:
        return self.jobs.get_job(str(profile_id), str(video_id))

    def _copy_into_managed_storage(
        self,
        profile_id: str,
        video_id: str,
        source_path: Path,
        save_dir: str | None = None,
        suffix_tag: str = "",
    ) -> Path:
        managed_path = Path(get_tracking_download_path(profile_id, video_id, save_dir))
        if suffix_tag:
            managed_path = managed_path.with_name(f"{managed_path.stem}{suffix_tag}{managed_path.suffix}")
        if source_path.suffix.lower() != managed_path.suffix.lower():
            managed_path = managed_path.with_suffix(source_path.suffix.lower())
        temporary_path = managed_path.with_suffix(managed_path.suffix + ".part")
        managed_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if temporary_path.exists():
                temporary_path.unlink()
            shutil.copy2(source_path, temporary_path)
            if temporary_path.stat().st_size != source_path.stat().st_size:
                raise IOError("Kích thước file sao chép vào Relay không khớp file Chrome.")
            os.replace(temporary_path, managed_path)
            self.jobs.set_download_path(profile_id, video_id, str(managed_path))
            return managed_path
        finally:
            try:
                if temporary_path.exists():
                    temporary_path.unlink()
            except OSError:
                pass

    def _copy_images(self, profile_id: str, video_id: str, images: list[Path], save_dir: str | None) -> None:
        copies = [
            self._copy_into_managed_storage(profile_id, video_id, image, save_dir, suffix_tag=f"_{number}")
            for number, image in enumerate(images, start=1)
        ]
        self.jobs.set_images(profile_id, video_id, [str(item) for item in copies])
        self.jobs.set_download_path(profile_id, video_id, str(copies[0]))

    def postpone(self, profile_id: str, video_id: str, hold) -> None:
        """Put a video back on the schedule for when the account may post again, with the reason on it."""
        self.jobs.set_schedule(profile_id, video_id, hold.scheduled_at)
        self.jobs.set_status(profile_id, video_id, "scheduled", error=hold.reason)
        logger.info("[Trung tâm đăng] Video %s của Profile %s dời lại. %s", video_id, profile_id, f"{hold.reason} Đăng lúc {hold.scheduled_at}.")

    def _start_processing(
        self,
        profile_id: str,
        profile: dict[str, Any],
        video: DouyinVideo,
        source: dict[str, Any],
        source_path: Path | None = None,
    ) -> bool:
        key = self._job_key(profile_id, video.aweme_id)
        with self._lock:
            running = self._threads.get(key)
            if running and running.is_alive():
                return False
            if self.pace is not None and str(source.get("source_key") or "") == LOCAL_SOURCE_KEY:
                job = self.jobs.get_job(profile_id, video.aweme_id) or {}
                hold = self.pace.claim(profile, job)
                if hold is not None:
                    self.postpone(profile_id, video.aweme_id, hold)
                    return False
                profile["_runtime_paced"] = True
            thread = threading.Thread(
                target=self._process_managed_upload,
                args=(profile_id, profile, video, source, source_path),
                daemon=True,
                name=f"local-upload-{profile_id}-{video.aweme_id}",
            )
            self._threads[key] = thread
            thread.start()
        return True

    def _process_managed_upload(
        self,
        profile_id: str,
        profile: dict[str, Any],
        video: DouyinVideo,
        source: dict[str, Any],
        source_path: Path | None = None,
    ) -> None:
        key = self._job_key(profile_id, video.aweme_id)
        try:
            failed = self.jobs.retry_job(profile_id, video.aweme_id)
            if failed is None:
                raise RuntimeError("Không thể đưa video extension trở lại hàng đợi.")

            logger.info(
                "[Đăng video local] Đã nhận video %s cho Profile %s từ %s.",
                video.aweme_id,
                profile_id,
                source_path or "managed storage",
            )
            worker = ProfileWorker(profile)
            worker.job_store = self.jobs
            worker.external_processing = False
            worker.process_video(video, source, _ExtensionMonitor())
        except Exception as exc:
            logger.exception(
                "[Đăng video local] Không thể xử lý video %s cho Profile %s: %s",
                video.aweme_id,
                profile_id,
                exc,
            )
            try:
                self.jobs.set_status(
                    profile_id,
                    video.aweme_id,
                    "failed_upload",
                    error=f"Xử lý video local thất bại: {exc}",
                )
            except Exception:
                pass
        finally:
            if self.pace is not None:
                self.pace.release(profile_id, video.aweme_id)
            with self._lock:
                self._threads.pop(key, None)

    def resume_pending_jobs(self, *, verification_only: bool = False) -> int:
        """Resume imported jobs that Relay owned before its last shutdown."""
        resumed = 0
        for job in self.jobs.list_jobs(include_terminal=False):
            source_key = str(job.get("source_key") or "")
            if source_key not in INGEST_SOURCE_KEYS:
                continue
            if verification_only and job.get("status") != "waiting_verification":
                continue
            if job_verification_hold(job):
                continue
            if str(job.get("status") or "") in {"scheduled", "unscheduled"}:
                continue
            if job.get("active") or str(job.get("status") or "").startswith("failed"):
                continue
            download_path = Path(str(job.get("download_path") or ""))
            if not download_path.is_file():
                continue
            profile_id = str(job.get("profile_id") or "")
            try:
                profile = self.profiles.load(profile_id)
                profile = self._profile_for_platforms(
                    profile,
                    list(job.get("enabled_platforms") or []),
                )
                profile = self._with_youtube_video_type(profile, str(job.get("youtube_video_type") or ""))
                video = DouyinVideo(**dict(job.get("video") or {}))
                source = {
                    "source_key": source_key,
                    "target_sec_uid": str(video.author_uid or "extension"),
                    "target_display_name": str(job.get("source_label") or EXTENSION_SOURCE_LABEL),
                    "enabled": True,
                }
                if self._start_processing(profile_id, profile, video, source):
                    resumed += 1
            except Exception as exc:
                logger.exception(
                    "[Tiện ích] Không thể khôi phục video %s cho Profile %s: %s",
                    job.get("video_id"),
                    profile_id,
                    exc,
                )
        return resumed

    def start_scheduled_job(self, profile_id: str, video_id: str) -> dict[str, Any] | None:
        """Start a persisted scheduled job when its publish time is due."""
        current = self.jobs.get_job(str(profile_id), str(video_id))
        if current is None or str(current.get("source_key") or "") != LOCAL_SOURCE_KEY:
            return None
        if str(current.get("status") or "") != "scheduled":
            return current
        hold = job_verification_hold(current)
        if hold:
            self.jobs.set_status(str(profile_id), str(video_id), "scheduled", error=verification_message(hold))
            return None
        download_path = Path(str(current.get("download_path") or ""))
        if not download_path.is_file():
            raise FileNotFoundError("Không còn bản sao video do Relay quản lý cho lịch đăng này.")

        profile = self.profiles.load(str(profile_id))
        profile = self._profile_for_platforms(
            profile,
            list(current.get("enabled_platforms") or []),
        )
        profile = self._with_youtube_video_type(profile, str(current.get("youtube_video_type") or ""))
        video = DouyinVideo(**dict(current.get("video") or {}))
        source = {
            "source_key": LOCAL_SOURCE_KEY,
            "target_sec_uid": str(video.author_uid or "local"),
            "target_display_name": str(current.get("source_label") or LOCAL_SOURCE_LABEL),
            "enabled": True,
        }
        self.jobs.set_status(str(profile_id), str(video_id), "downloaded")
        self._start_processing(str(profile_id), profile, video, source, download_path)
        return self.jobs.get_job(str(profile_id), str(video_id))

    def retry_imported_job(self, profile_id: str, video_id: str) -> dict[str, Any] | None:
        """Restart a failed imported job, including Publish Center jobs."""
        current = self.jobs.get_job(str(profile_id), str(video_id))
        if current is None or str(current.get("source_key") or "") not in INGEST_SOURCE_KEYS:
            return None
        status = str(current.get("status") or "")
        if not (status.startswith("failed") or status == "cancelled"):
            return current
        hold = job_verification_hold(current)
        if hold:
            raise AccountVerificationRequired(verification_message(hold))
        running = self._threads.get(self._job_key(str(profile_id), str(video_id)))
        if running and running.is_alive():
            # A stopped upload whose browser step has not given up yet: starting again now would do nothing.
            raise RuntimeError("Lượt đăng trước vẫn chưa dừng hẳn. Hãy đợi ít phút rồi thử lại.")
        download_path = Path(str(current.get("download_path") or ""))
        if not download_path.is_file():
            raise FileNotFoundError("Không còn bản sao video do Relay quản lý để thử lại.")

        profile = self.profiles.load(str(profile_id))
        profile = self._profile_for_platforms(
            profile,
            list(current.get("enabled_platforms") or []),
        )
        profile = self._with_youtube_video_type(profile, str(current.get("youtube_video_type") or ""))
        video = DouyinVideo(**dict(current.get("video") or {}))
        source = {
            "source_key": str(current.get("source_key") or ""),
            "target_sec_uid": str(video.author_uid or "local"),
            "target_display_name": str(current.get("source_label") or LOCAL_SOURCE_LABEL),
            "enabled": True,
        }
        self.jobs.retry_job(str(profile_id), str(video_id), include_cancelled=True)
        self._start_processing(str(profile_id), profile, video, source, download_path)
        return self.jobs.get_job(str(profile_id), str(video_id))
