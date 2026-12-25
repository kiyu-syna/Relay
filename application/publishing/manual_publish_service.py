from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4
import core.config as app_config
from core import account_alerts

from application.publishing.cover_validation import validate_cover_image
from profile_automation.uploaders.photo_post import PHOTO_PLATFORMS, validate_photos
from core.utils import logger
from application.publishing.extension_upload_service import (
    INGEST_SOURCE_KEYS,
    LOCAL_SOURCE_KEY,
    LOCAL_SOURCE_LABEL,
    SUPPORTED_PLATFORMS,
    ExtensionUploadRequest,
    ExtensionUploadService,
)
from application.publishing.publisher_ready_check_service import PublisherReadyCheckService
from core.account_alerts import job_verification_hold, verification_hold, verification_message


READY_CHECK_PREFLIGHT = timedelta(minutes=10)
# A video later than this when Relay finds it overdue is moved to a new slot instead of posted late.
MISSED_GRACE = timedelta(minutes=30)
# Opening Relay never triggers a burst of browser launches.
LOGIN_CHECK_FIRST_DELAY_SECONDS = 300


def login_check_interval_seconds() -> int:
    settings = app_config.settings
    if settings.get("LOGIN_CHECK_ENABLED", True) is False:
        return 0
    try:
        minutes = int(settings.get("LOGIN_CHECK_INTERVAL_MINUTES", 30))
    except (ValueError, TypeError):
        minutes = 30
    return max(5, min(1440, minutes)) * 60


@dataclass(frozen=True)
class ManualPublishTarget:
    profile_id: str
    platforms: tuple[str, ...]
    youtube_video_type: str = ""


@dataclass(frozen=True)
class ManualPublishItem:
    file_path: str
    caption: str
    scheduled_at: str = ""
    cover_path: str = ""  # optional cover image; platforms that support one use it
    video_id: str = ""
    youtube_title: str = ""  # empty: YouTube takes its title from the caption
    source_url: str = ""
    source_label: str = ""
    create_time: int = 0
    duration_ms: int = 0
    like_count: int = 0
    play_count: int = 0
    author_uid: str = ""
    author_nickname: str = ""
    download_url: str = ""
    image_paths: tuple[str, ...] = ()  # set for a photo post


@dataclass(frozen=True)
class ManualPublishRequest:
    file_paths: tuple[str, ...] = ()
    caption: str = ""
    batch_name: str = ""
    targets: tuple[ManualPublishTarget, ...] = ()
    items: tuple[ManualPublishItem, ...] = ()
    # Items without a time go to the calendar's unscheduled list instead of publishing now.
    hold_unscheduled: bool = False


class ManualPublishService:
    """Turns local files into normal Relay upload jobs."""

    @staticmethod
    def _validate_cover_path(value: str) -> str:
        return validate_cover_image(value)

    def __init__(
        self,
        ingest: ExtensionUploadService,
        ready_check: PublisherReadyCheckService | None = None,
    ) -> None:
        self.ingest = ingest
        self.ready_check = ready_check or PublisherReadyCheckService(ingest.profiles)
        self.pace = getattr(ingest, "pace", None)
        if self.pace is not None and isinstance(self.ready_check, PublisherReadyCheckService):
            self.ready_check.on_result = self.pace.note_check
        self._scheduler_lock = threading.RLock()
        self._scheduler_stop = threading.Event()
        self._scheduler_thread: threading.Thread | None = None

    def _awake(self, profile_id: str, platforms) -> tuple[str, ...]:
        """Without the platforms resting after a warning: nothing opens those on its own."""
        return self.pace.awake(profile_id, platforms) if self.pace is not None else tuple(platforms)

    def list_profiles(self) -> list[dict[str, Any]]:
        rows = self.ingest.list_profiles()
        for row in rows:
            platforms = [
                platform
                for platform, enabled in (row.get("platforms") or {}).items()
                if enabled
            ]
            row["readiness"] = (
                self.ready_check.profile_states(str(row["id"]), platforms)
                if platforms
                else {}
            )
        return rows

    def readiness_snapshot(self) -> dict[str, Any]:
        return self.ready_check.snapshot()

    def refresh_readiness(
        self,
        targets: tuple[ManualPublishTarget, ...],
        *,
        force: bool = True,
    ) -> dict[str, Any]:
        return self.ready_check.start_checks(
            ((target.profile_id, target.platforms) for target in targets),
            force=force,
        )

    def list_jobs(self, limit: int = 100) -> dict[str, Any]:
        rows = [
            job
            for job in self.ingest.jobs.list_jobs(include_terminal=True)
            if str(job.get("source_key") or "") == LOCAL_SOURCE_KEY
        ]
        return {"jobs": rows[:limit], "total": len(rows)}

    def reschedule(
        self,
        profile_id: str,
        video_id: str,
        scheduled_at: str = "",
        *,
        publish_now: bool = False,
    ) -> dict[str, Any]:
        """Move a Publish Center video to a new publish time.

        Works for videos still waiting for their time and for failed ones (they are scheduled
        again). Platforms that already published are skipped when it runs. ``publish_now`` sets
        the time to this moment, so the scheduler (which checks every couple of seconds) starts
        it right away after its usual readiness check.
        """
        if publish_now:
            scheduled = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        else:
            scheduled = self._normalize_scheduled_at(scheduled_at)
        if not scheduled:
            raise ValueError("Hãy chọn thời gian đăng.")
        current = self.ingest.jobs.get_job(str(profile_id), str(video_id))
        if current is None or str(current.get("source_key") or "") != LOCAL_SOURCE_KEY:
            raise KeyError(f"{profile_id}:{video_id}")
        status = str(current.get("status") or "")
        if status not in {"scheduled", "unscheduled"} and not status.startswith("failed"):
            raise RuntimeError("Chỉ đổi được lịch của video chưa xếp lịch, đang chờ đến giờ hoặc bị lỗi.")
        if not Path(str(current.get("download_path") or "")).is_file():
            raise FileNotFoundError("Không còn bản sao video do Relay quản lý cho lịch đăng này.")
        job = self.ingest.jobs.set_schedule(str(profile_id), str(video_id), scheduled)
        return job

    def submit(self, request: ManualPublishRequest) -> dict[str, Any]:
        requested_items = request.items or tuple(
            ManualPublishItem(file_path=file_path, caption=request.caption)
            for file_path in request.file_paths
        )
        if not requested_items:
            raise ValueError("Hãy chọn ít nhất một video local.")
        if not request.targets:
            raise ValueError("Hãy chọn ít nhất một Profile để đăng.")

        normalized_items: list[tuple[Path, ManualPublishItem, str, str, str]] = []
        for index, item in enumerate(requested_items, start=1):
            resolved_path = (
                validate_photos(item.image_paths)[0]
                if item.image_paths else self.ingest._validate_file_path(item.file_path)
            )
            caption = str(item.caption or "").strip()
            if not caption:
                raise ValueError(f"Video {index} chưa có caption.")
            scheduled_at = self._normalize_scheduled_at(item.scheduled_at)
            cover = self._validate_cover_path(item.cover_path)
            normalized_items.append((resolved_path, item, caption, scheduled_at, cover))

        profile_rows = {row["id"]: row for row in self.list_profiles()}
        normalized_targets: list[ManualPublishTarget] = []
        seen_profiles: set[str] = set()
        for target in request.targets:
            profile_id = self.ingest.profiles.normalize_profile_id(target.profile_id)
            if profile_id in seen_profiles:
                raise ValueError(f"Profile {profile_id} bị chọn lặp lại.")
            seen_profiles.add(profile_id)
            profile_row = profile_rows.get(profile_id)
            if not profile_row:
                raise ValueError(f"Không tìm thấy Profile {profile_id}.")
            if not profile_row.get("available"):
                raise ValueError(str(profile_row.get("reason") or f"Profile {profile_id} chưa sẵn sàng."))

            platforms = tuple(
                dict.fromkeys(
                    str(item).strip().lower()
                    for item in target.platforms
                    if str(item).strip()
                )
            )
            if not platforms:
                raise ValueError(f"Hãy chọn nền tảng cho Profile {profile_id}.")
            unknown = [item for item in platforms if item not in SUPPORTED_PLATFORMS]
            if unknown:
                raise ValueError(f"Nền tảng không được hỗ trợ: {', '.join(unknown)}")
            unavailable = [
                item
                for item in platforms
                if not bool((profile_row.get("platforms") or {}).get(item, False))
            ]
            if unavailable:
                raise ValueError(
                    f"Profile {profile_id} chưa bật nền tảng: {', '.join(unavailable)}"
                )
            video_type = str(target.youtube_video_type or "")
            if video_type and video_type not in {"shorts", "regular"}:
                raise ValueError("Kiểu video YouTube không hợp lệ.")
            normalized_targets.append(ManualPublishTarget(profile_id, platforms, video_type if "youtube" in platforms else ""))

        if any(item.image_paths for _path, item, *_rest in normalized_items) and not any(
            set(target.platforms) & set(PHOTO_PLATFORMS) for target in normalized_targets
        ):
            raise ValueError("Bài ảnh chỉ đăng được lên Facebook, Instagram và Threads. Hãy chọn ít nhất một nền tảng trong số này.")

        batch_id = uuid4().hex[:12]
        batch_name = str(request.batch_name or "").strip()[:160]
        if not batch_name:
            batch_name = f"Lô video {datetime.now().astimezone().strftime('%d/%m/%Y %H:%M')}"
        accepted: list[dict[str, Any]] = []
        scheduled_count = 0
        for index, (file_path, item, caption, scheduled_at, cover_path) in enumerate(normalized_items, start=1):
            video_id = str(item.video_id or "").strip() or f"local_{batch_id}_{index}"
            source_label = str(item.source_label or "").strip() or f"{LOCAL_SOURCE_LABEL} · {file_path.name}"
            if scheduled_at:
                scheduled_count += 1
            for target in normalized_targets:
                platforms = target.platforms
                if item.image_paths:
                    platforms = tuple(name for name in platforms if name in PHOTO_PLATFORMS)
                    if not platforms:
                        continue
                result = self.ingest.submit(
                    ExtensionUploadRequest(
                        profile_id=target.profile_id,
                        video_id=video_id,
                        file_path=str(file_path),
                        description=caption,
                        source_url=str(item.source_url or ""),
                        create_time=max(0, int(item.create_time or 0)),
                        duration_ms=max(0, int(item.duration_ms or 0)),
                        like_count=max(0, int(item.like_count or 0)),
                        play_count=max(0, int(item.play_count or 0)),
                        author_uid=str(item.author_uid or ""),
                        author_nickname=str(item.author_nickname or ""),
                        download_url=str(item.download_url or ""),
                        source_key=LOCAL_SOURCE_KEY,
                        source_label=source_label,
                        platforms=platforms,
                        use_supplied_caption=True,
                        scheduled_at=scheduled_at,
                        cover_path=cover_path,
                        youtube_title=str(item.youtube_title or "").strip()[:100],
                        batch_id=batch_id,
                        batch_name=batch_name,
                        youtube_video_type=target.youtube_video_type,
                        hold=bool(request.hold_unscheduled and not scheduled_at),
                        image_paths=tuple(item.image_paths),
                    )
                )
                accepted.append(
                    {
                        "profile_id": target.profile_id,
                        "video_id": video_id,
                        "file_name": file_path.name,
                        "file_path": str(file_path),
                        "platforms": list(platforms),
                        "scheduled_at": scheduled_at,
                        "accepted": bool(result.get("accepted")),
                        "job": result.get("job"),
                    }
                )
        # Sign-in is checked after the jobs exist (in the background); the scheduler holds a job
        # back until its accounts are ready, so a missing session never blocks creating jobs.
        try:
            # A video that goes out right now needs no pre-check: the upload itself finds out, and a check
            # opening the same browser at the same moment is exactly what breaks it.
            if scheduled_count or request.hold_unscheduled:
                checks = [(target.profile_id, self._awake(target.profile_id, target.platforms)) for target in normalized_targets]
                self.ready_check.start_checks((check for check in checks if check[1]), force=False)
        except Exception:  # noqa: BLE001 - a failed check must not undo the created jobs
            logger.exception("Could not start the sign-in check after creating jobs")
        return {
            "ok": True,
            "batch_id": batch_id,
            "batch_name": batch_name,
            "file_count": len(normalized_items),
            "job_count": len(accepted),
            "scheduled_count": scheduled_count,
            "held_count": (len(normalized_items) - scheduled_count) if request.hold_unscheduled else 0,
            "immediate_count": 0 if request.hold_unscheduled else len(normalized_items) - scheduled_count,
            "jobs": accepted,
        }

    @staticmethod
    def _normalize_scheduled_at(value: str, *, now: datetime | None = None) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        try:
            scheduled = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Thời gian đặt lịch không hợp lệ.") from exc
        if scheduled.tzinfo is None:
            scheduled = scheduled.astimezone()
        scheduled_utc = scheduled.astimezone(timezone.utc)
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        if scheduled_utc <= current + timedelta(seconds=30):
            raise ValueError("Thời gian đặt lịch phải sau hiện tại ít nhất 30 giây.")
        if scheduled_utc > current + timedelta(days=365):
            raise ValueError("Chỉ có thể đặt lịch trong vòng 365 ngày.")
        return scheduled_utc.isoformat(timespec="seconds").replace("+00:00", "Z")

    @staticmethod
    def _scheduled_datetime(value: str) -> datetime | None:
        raw = str(value or "").strip()
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
        return parsed.astimezone(timezone.utc)

    def _reschedule_missed(self, jobs: list[dict[str, Any]], current: datetime) -> None:
        """Move videos whose time passed while Relay was off to the profile's next free slots."""
        from application.publishing.calendar_service import CalendarService

        calendar = CalendarService(self)
        settings = calendar.profile_settings()
        local_now = current.astimezone()
        by_profile: dict[str, list[dict[str, Any]]] = {}
        for job in sorted(jobs, key=lambda item: str(item.get("scheduled_at") or "")):
            by_profile.setdefault(str(job.get("profile_id") or ""), []).append(job)
        moved: list[dict[str, str]] = []
        unplaced = 0
        for profile_id, items in by_profile.items():
            hours = (settings.get(profile_id) or {}).get("publish_hours") or ["17:00"]
            placed: dict[str, str] = {}
            try:
                plan = calendar.plan(
                    [{"profile_id": profile_id, "video_id": str(item["video_id"])} for item in items],
                    start_day=local_now.date(),
                    per_day=len(hours),
                    hours=hours,
                    now=local_now,
                )
                placed = {str(entry["video_id"]): str(entry["scheduled_at"]) for entry in plan["assignments"]}
            except Exception:
                logger.exception("[Trung tâm đăng] Không xếp lại được video lỡ lịch của Profile %s", profile_id)
            for item in items:
                video_id = str(item["video_id"])
                try:
                    target = placed.get(video_id)
                    if target:
                        updated = self.ingest.jobs.set_schedule(profile_id, video_id, self._normalize_scheduled_at(target))
                        moved.append({"profile_id": profile_id, "when": str(updated.get("scheduled_at") or "")})
                    else:
                        self.ingest.jobs.clear_schedule(profile_id, video_id)
                        unplaced += 1
                except Exception:
                    logger.exception("[Trung tâm đăng] Không cập nhật được video lỡ lịch %s:%s", profile_id, video_id)
        logger.warning(
            "[Trung tâm đăng] %s video lỡ lịch khi Relay không chạy: đã xếp lại %s, chưa xếp được %s.",
            len(jobs),
            len(moved),
            unplaced,
        )

    def run_due_jobs(self, *, now: datetime | None = None) -> int:
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        started = 0
        candidates: list[dict[str, Any]] = []
        missed: list[dict[str, Any]] = []
        resume_verified = False
        for job in self.ingest.jobs.list_jobs(include_terminal=False):
            if (job.get("status") == "waiting_verification" and not job.get("active")
                    and job.get("source_key") in INGEST_SOURCE_KEYS and not job_verification_hold(job)):
                resume_verified = True
            if str(job.get("source_key") or "") != LOCAL_SOURCE_KEY:
                continue
            if str(job.get("status") or "") != "scheduled" or job.get("active"):
                continue
            scheduled = self._scheduled_datetime(str(job.get("scheduled_at") or ""))
            if scheduled is None or scheduled > current + READY_CHECK_PREFLIGHT:
                continue
            hold = job_verification_hold(job)
            if hold:
                error = verification_message(hold)
                if job.get("last_error") != error:
                    self.ingest.jobs.set_status(job["profile_id"], job["video_id"], "scheduled", error=error)
                    account_alerts.ALERTS.event(job["profile_id"], hold["platform"], "deferred",
                                                area="publish", task_id=job["video_id"], detail=hold["kind"])
                continue
            (missed if scheduled < current - MISSED_GRACE else candidates).append(job)
        if missed:
            self._reschedule_missed(missed, current)
        for job in candidates:
            scheduled = self._scheduled_datetime(str(job.get("scheduled_at") or ""))
            profile_id = str(job.get("profile_id") or "")
            video_id = str(job.get("video_id") or "")
            due_now = scheduled <= current
            try:
                if self.pace is not None:
                    hold = self.pace.check(self.ingest.profiles.load(profile_id), job, at=scheduled.timestamp())
                    if hold is not None:
                        self.ingest.postpone(profile_id, video_id, hold)
                        continue
                platforms = self._awake(profile_id, (
                    str(item) for item in job.get("enabled_platforms") or ()
                    if not verification_hold(profile_id, str(item))
                    and ((job.get("platforms") or {}).get(item) or {}).get("status") not in {"success", "skipped"}
                ))
                if not platforms:
                    continue  # resting now, awake again by its time
                readiness = self.ready_check.ensure_ready(
                    profile_id,
                    platforms,
                    force=False,
                )
                if not readiness.get("ready"):
                    error = f"Đang chờ kiểm tra sẵn sàng: {readiness.get('message') or 'tài khoản chưa sẵn sàng.'}"
                    if str(job.get("last_error") or "") != error:
                        self.ingest.jobs.set_status(
                            profile_id,
                            video_id,
                            "scheduled",
                            error=error,
                    )
                    continue
                if not due_now:
                    if str(job.get("last_error") or "").startswith("Đang chờ kiểm tra sẵn sàng:"):
                        self.ingest.jobs.set_status(profile_id, video_id, "scheduled")
                    continue
                result = self.ingest.start_scheduled_job(profile_id, video_id)
                if result is not None:
                    started += 1
            except Exception as exc:
                logger.exception(
                    "[Trung tâm đăng] Không thể bắt đầu video đã lên lịch %s cho Profile %s: %s",
                    video_id,
                    profile_id,
                    exc,
                )
                try:
                    self.ingest.jobs.set_status(
                        profile_id,
                        video_id,
                        "failed_upload" if due_now else "scheduled",
                        error=(
                            f"Không thể bắt đầu lịch đăng: {exc}"
                            if due_now
                            else f"Đang chờ kiểm tra sẵn sàng: {exc}"
                        ),
                    )
                except Exception:
                    pass
        if resume_verified:
            started += self.ingest.resume_pending_jobs(verification_only=True)
        return started

    def start_scheduler(self) -> bool:
        with self._scheduler_lock:
            if self._scheduler_thread and self._scheduler_thread.is_alive():
                return False
            self._scheduler_stop = threading.Event()
            self._scheduler_thread = threading.Thread(
                target=self._scheduler_loop,
                daemon=True,
                name="publish-center-scheduler",
            )
            self._scheduler_thread.start()
            return True

    def run_periodic_login_check(self, *, force: bool = False) -> int:
        """Re-check the sign-in of every enabled account that is not busy publishing.

        Returns how many profiles were queued. Accounts with an active upload are skipped: they
        prove their own session, and a second browser visit would only get in the way.
        """
        busy = {
            str(job.get("profile_id") or "")
            for job in self.ingest.jobs.list_jobs(include_terminal=False)
            if job.get("active")
        }
        targets: list[tuple[str, tuple[str, ...]]] = []
        for row in self.ingest.list_profiles():
            profile_id = str(row.get("id") or "")
            platforms = tuple(
                platform for platform, enabled in (row.get("platforms") or {}).items() if enabled
            )
            platforms = self._awake(profile_id, platforms)
            if profile_id and platforms and profile_id not in busy:
                targets.append((profile_id, platforms))
        if not targets:
            return 0
        try:
            self.ready_check.start_checks(targets, force=force)
        except Exception:  # noqa: BLE001 - a failed background check must never stop the scheduler
            logger.exception("[Trung tâm đăng] Không bắt đầu được lượt kiểm tra đăng nhập định kỳ")
            return 0
        return len(targets)

    def _scheduler_loop(self) -> None:
        self.run_due_jobs()
        interval = login_check_interval_seconds()
        next_check = time.monotonic() + min(LOGIN_CHECK_FIRST_DELAY_SECONDS, interval) if interval else None
        while not self._scheduler_stop.wait(2):
            self.run_due_jobs()
            now = time.monotonic()
            current_interval = login_check_interval_seconds()
            if current_interval != interval:
                interval = current_interval
                next_check = now + interval if interval else None
            if next_check is not None and now >= next_check:
                next_check = now + interval
                self.run_periodic_login_check(force=True)

    def stop_scheduler(self) -> None:
        with self._scheduler_lock:
            thread = self._scheduler_thread
            self._scheduler_stop.set()
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=5)
        with self._scheduler_lock:
            if self._scheduler_thread is thread:
                self._scheduler_thread = None
        self.ready_check.stop()

    def retry(self, profile_id: str, video_id: str) -> dict[str, Any] | None:
        current = self.ingest.jobs.get_job(str(profile_id), str(video_id))
        if current is None or str(current.get("source_key") or "") != LOCAL_SOURCE_KEY:
            return None
        done = {
            name
            for name, state in (current.get("platforms") or {}).items()
            if isinstance(state, dict) and str(state.get("status") or "") == "success"
        }
        # Only the platforms that will actually be tried again need a sign-in check; the ones that already posted do not.
        platforms = tuple(
            str(item) for item in current.get("enabled_platforms") or () if str(item) not in done
        ) or tuple(str(item) for item in current.get("enabled_platforms") or ())
        readiness = self.ready_check.ensure_ready(str(profile_id), platforms, force=False)
        if not readiness.get("ready"):
            raise RuntimeError(
                f"Kiểm tra sẵn sàng Profile {profile_id}: {readiness.get('message') or 'tài khoản chưa sẵn sàng.'}"
            )
        return self.ingest.retry_imported_job(str(profile_id), str(video_id))

    def cancel(self, profile_id: str, video_id: str) -> dict[str, Any] | None:
        current = self.ingest.jobs.get_job(str(profile_id), str(video_id))
        if current is None or str(current.get("source_key") or "") != LOCAL_SOURCE_KEY:
            return None
        return self.ingest.jobs.cancel_job(
            str(profile_id),
            str(video_id),
            reason="Người dùng hủy video từ Publish Center.",
        )

    def delete(self, profile_id: str, video_id: str) -> dict[str, Any] | None:
        return self.ingest.jobs.dismiss_job(
            str(profile_id),
            str(video_id),
            reason="Người dùng xóa video khỏi hàng đợi Publish Center.",
            source_key=LOCAL_SOURCE_KEY,
        )

    def reset_jobs(self) -> dict[str, Any]:
        return self.ingest.jobs.dismiss_jobs(
            source_key=LOCAL_SOURCE_KEY,
            reason="Người dùng reset hàng đợi Publish Center.",
        )
