"""Calendar view and bulk rescheduling of Publish Center videos."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from application.publishing.extension_upload_service import LOCAL_SOURCE_KEY
from application.publishing.schedule_planner import (
    PlannedPost,
    format_hours,
    parse_hours,
    plan_schedule,
)

PLATFORMS = ("tiktok", "facebook", "youtube", "x", "instagram", "threads")
MOVABLE_STATUSES = {"scheduled", "unscheduled"}


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(value: str) -> datetime | None:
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


def _local_day(value: datetime) -> date:
    return value.astimezone().date()


class CalendarService:
    def __init__(self, manual_publish):
        self.manual_publish = manual_publish
        self.profiles = manual_publish.ingest.profiles

    def _profile_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        directory = self.profiles.profile_dir
        if not directory.exists():
            return rows
        for path in sorted(directory.glob("profile_*.json")):
            profile_id = path.stem.removeprefix("profile_")
            try:
                rows.append({**self.profiles.load(profile_id), "id": profile_id})
            except Exception:
                continue
        return rows

    @property
    def jobs(self):
        return self.manual_publish.ingest.jobs

    # ---- reading -----------------------------------------------------------------------------
    def _local_jobs(self) -> list[dict[str, Any]]:
        return [
            job
            for job in self.jobs.list_jobs(include_terminal=True)
            if str(job.get("source_key") or "") == LOCAL_SOURCE_KEY
        ]

    def profile_settings(self) -> dict[str, dict[str, Any]]:
        settings: dict[str, dict[str, Any]] = {}
        for row in self._profile_rows():
            profile_id = str(row.get("id") or "")
            if not profile_id:
                continue
            limits = {}
            gaps = {}
            for platform in PLATFORMS:
                section = row.get(platform) or {}
                limits[platform] = max(0, int(section.get("daily_limit") or 0))
                gaps[platform] = max(0, int(section.get("min_interval_minutes") or 0))
            settings[profile_id] = {
                "name": str(row.get("name") or f"Profile {profile_id}"),
                "daily_limits": limits,
                "min_gaps": gaps,
                "publish_hours": format_hours(parse_hours(row.get("publish_hours") or [])) or ["17:00"],
                "enabled_platforms": [p for p in PLATFORMS if (row.get(p) or {}).get("enabled")],
            }
        return settings

    @staticmethod
    def _item(job: dict[str, Any]) -> dict[str, Any]:
        path = Path(str(job.get("download_path") or ""))
        return {
            "profile_id": str(job.get("profile_id") or ""),
            "video_id": str(job.get("video_id") or ""),
            "status": str(job.get("status") or ""),
            "scheduled_at": str(job.get("scheduled_at") or ""),
            "caption": str(job.get("caption") or ""),
            "batch_name": str(job.get("batch_name") or ""),
            "enabled_platforms": list(job.get("enabled_platforms") or []),
            "platforms": job.get("platforms") or {},
            "last_error": str(job.get("last_error") or ""),
            "active": bool(job.get("active")),
            "updated_at": str(job.get("updated_at") or ""),
            "source_label": str(job.get("source_label") or ""),
            "media_available": bool(path.name and path.is_file()),
        }

    def overview(self, start: str = "", end: str = "") -> dict[str, Any]:
        """Videos on the calendar between ``start`` and ``end`` (ISO) plus the unscheduled ones."""
        lower, upper = _parse(start), _parse(end)
        scheduled, unscheduled = [], []
        for job in self._local_jobs():
            if job.get("dismissed_at") or str(job.get("status") or "") in {"cancelled", "ignored"}:
                continue
            if str(job.get("status") or "") == "unscheduled":
                unscheduled.append(self._item(job))
                continue
            moment = _parse(str(job.get("scheduled_at") or ""))
            if moment is None:
                continue
            if lower and moment < lower:
                continue
            if upper and moment >= upper:
                continue
            scheduled.append(self._item(job))
        scheduled.sort(key=lambda item: item["scheduled_at"])
        return {
            "items": scheduled,
            "unscheduled": unscheduled,
            "profiles": self.profile_settings(),
        }

    # ---- helpers for caps and existing posts ---------------------------------------------------
    def _existing_posts(self, exclude: set[tuple[str, str]] | None = None) -> list[PlannedPost]:
        excluded = exclude or set()
        posts: list[PlannedPost] = []
        for job in self._local_jobs():
            key = (str(job.get("profile_id") or ""), str(job.get("video_id") or ""))
            if key in excluded or job.get("dismissed_at"):
                continue
            if str(job.get("status") or "") in {"cancelled", "ignored", "unscheduled"}:
                continue
            moment = _parse(str(job.get("scheduled_at") or ""))
            if moment is not None:
                posts.append(PlannedPost(key[0], moment))
        return posts

    @staticmethod
    def _cap_for(settings: dict[str, Any], platforms: list[str]) -> int:
        caps = [
            settings["daily_limits"].get(platform, 0)
            for platform in (platforms or settings["enabled_platforms"])
            if settings["daily_limits"].get(platform, 0) > 0
        ]
        return min(caps) if caps else 0

    @staticmethod
    def _gap_for(settings: dict[str, Any], platforms: list[str]) -> int:
        gaps = [settings["min_gaps"].get(platform, 0) for platform in (platforms or settings["enabled_platforms"])]
        return max(gaps) if gaps else 0

    # ---- planning ------------------------------------------------------------------------------
    def plan(
        self,
        videos: list[dict[str, str]],
        *,
        start_day: date,
        per_day: int = 1,
        day_step: int = 1,
        hours: list[str] | None = None,
        window_start: str = "10:00",
        window_end: str = "21:00",
        jitter_minutes: int = 0,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        settings = self.profile_settings()
        selected = {(str(v["profile_id"]), str(v["video_id"])) for v in videos}
        job_by_key = {
            (str(job.get("profile_id")), str(job.get("video_id"))): job for job in self._local_jobs()
        }
        caps: dict[str, int] = {}
        gaps: dict[str, int] = {}
        for profile_id, video_id in selected:
            job = job_by_key.get((profile_id, video_id))
            profile = settings.get(profile_id)
            if job is None or profile is None:
                continue
            platforms = list(job.get("enabled_platforms") or [])
            cap = self._cap_for(profile, platforms)
            if cap:
                caps[profile_id] = min(cap, caps[profile_id]) if profile_id in caps else cap
            gaps[profile_id] = max(gaps.get(profile_id, 0), self._gap_for(profile, platforms))
        usable = [v for v in videos if (str(v["profile_id"]), str(v["video_id"])) in job_by_key]
        result = plan_schedule(
            [{"profile_id": str(v["profile_id"]), "video_id": str(v["video_id"])} for v in usable],
            start_day=start_day,
            now=now or datetime.now().astimezone(),
            per_day=per_day,
            day_step=day_step,
            hours=hours or [],
            window_start=window_start,
            window_end=window_end,
            daily_caps=caps,
            min_gaps=gaps,
            existing=self._existing_posts(exclude=selected),
            jitter_minutes=jitter_minutes,
            seed=f"{start_day.isoformat()}|{per_day}|{day_step}",
        )
        return {
            "assignments": result.assignments,
            "unplaced": result.unplaced,
            "warnings": result.warnings,
        }

    # ---- moving ----------------------------------------------------------------------------------
    def move(self, moves: list[dict[str, Any]], *, allow_over_limit: bool = False) -> dict[str, Any]:
        """Set (or clear) the publish time of several videos at once, all or nothing."""
        settings = self.profile_settings()
        prepared: list[tuple[dict[str, Any], str | None]] = []
        for move in moves:
            profile_id, video_id = str(move["profile_id"]), str(move["video_id"])
            job = self.jobs.get_job(profile_id, video_id)
            if job is None or str(job.get("source_key") or "") != LOCAL_SOURCE_KEY:
                raise KeyError(f"{profile_id}:{video_id}")
            status = str(job.get("status") or "")
            if job.get("active") or (status not in MOVABLE_STATUSES and not status.startswith("failed")):
                raise RuntimeError("Chỉ đổi được lịch của video đang chờ đến giờ, chưa xếp lịch hoặc bị lỗi.")
            if not Path(str(job.get("download_path") or "")).is_file():
                raise FileNotFoundError("Không còn bản sao video do Relay quản lý cho lịch đăng này.")
            target = move.get("scheduled_at")
            normalized = self.manual_publish._normalize_scheduled_at(str(target)) if target else None
            prepared.append((job, normalized))

        warnings = self._warnings(prepared, settings)
        if warnings and not allow_over_limit:
            return {"applied": False, "warnings": warnings, "moved": []}
        moved = []
        for job, normalized in prepared:
            profile_id, video_id = str(job["profile_id"]), str(job["video_id"])
            if normalized:
                moved.append(self.jobs.set_schedule(profile_id, video_id, normalized))
            else:
                moved.append(self.jobs.clear_schedule(profile_id, video_id))
        return {"applied": True, "warnings": warnings, "moved": moved}

    def _warnings(
        self,
        prepared: list[tuple[dict[str, Any], str | None]],
        settings: dict[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        moving = {(str(job["profile_id"]), str(job["video_id"])) for job, _ in prepared}
        counts: dict[tuple[str, date], int] = defaultdict(int)
        for post in self._existing_posts(exclude=moving):
            counts[(post.profile_id, _local_day(post.when))] += 1
        incoming: dict[tuple[str, date], list[dict[str, Any]]] = defaultdict(list)
        for job, normalized in prepared:
            moment = _parse(normalized or "")
            if moment is not None:
                incoming[(str(job["profile_id"]), _local_day(moment))].append(job)
        warnings: list[dict[str, Any]] = []
        for (profile_id, day), jobs in incoming.items():
            profile = settings.get(profile_id)
            if profile is None:
                continue
            cap = min(
                (c for c in (self._cap_for(profile, list(job.get("enabled_platforms") or [])) for job in jobs) if c),
                default=0,
            )
            total = counts[(profile_id, day)] + len(jobs)
            if cap and total > cap:
                warnings.append(
                    {
                        "type": "over_limit",
                        "profile_id": profile_id,
                        "date": day.isoformat(),
                        "count": total,
                        "limit": cap,
                        "message": f"Hồ sơ {profile_id}, ngày {day.strftime('%d/%m')}: {total}/{cap} video, vượt giới hạn mỗi ngày.",
                    }
                )
        return warnings
