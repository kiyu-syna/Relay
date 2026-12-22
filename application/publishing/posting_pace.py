"""When a Publish Center video may go out: the gap between posts, the daily cap and rests after a warning.

A video that has to wait is put back on the schedule with the time it will go out and the reason, so the profile's
browser stays free meanwhile. Platforms that cannot post for hours (capped, paused, resting) only hold a video back
when none of its platforms can post; otherwise the others go out and those fail with their reason.
"""
from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from application.publishing.schedule_planner import parse_hours
from profile_automation.uploaders import platform_pause, upload_cooldown
from core.account_alerts import classify_issue

HOLD_PREFIX = "Giãn nhịp đăng:"
NAMES = upload_cooldown.PLATFORM_NAMES


@dataclass(frozen=True)
class Hold:
    until: float
    reason: str

    @property
    def scheduled_at(self) -> str:
        return datetime.fromtimestamp(self.until, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(value: Any) -> float:
    try:
        return datetime.fromisoformat(str(value or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


class PostingPace:
    def __init__(self, jobs, clock=time.time, rng: random.Random | None = None) -> None:
        self.jobs = jobs
        self._clock = clock
        self._rng = rng or random.Random()
        self._lock = threading.RLock()
        # Uploads running now: their post is not recorded yet but already counts. {(profile, platform): {video: start}}
        self._running: dict[tuple[str, str], dict[str, float]] = {}

    # -- account rests --------------------------------------------------------------------------------------------
    def awake(self, profile_id: str, platforms: Iterable[str]) -> tuple[str, ...]:
        """The platforms that are not resting after a warning."""
        return tuple(p for p in platforms if platform_pause.rest_status(str(profile_id), p)[0] <= 0)

    def note_check(self, profile_id: str, platform: str, ready: bool, message: str) -> None:
        """A sign-in check's answer: a good one ends the rest, a CAPTCHA or a verification starts one."""
        if ready:
            platform_pause.end_rest(profile_id, platform)
        elif classify_issue(message) in platform_pause.REST_KINDS:
            platform_pause.rest_after_warning(profile_id, platform, message, kind=classify_issue(message))

    # -- deciding -------------------------------------------------------------------------------------------------
    @staticmethod
    def _todo(job: dict[str, Any]) -> tuple[str, ...]:
        states = job.get("platforms") or {}
        return tuple(
            p for p in job.get("enabled_platforms") or () if (states.get(p) or {}).get("status") not in {"success", "skipped"}
        )

    @staticmethod
    def _limit(profile: dict[str, Any], platform: str) -> int:
        try:
            return max(0, int((profile.get(platform) or {}).get("daily_limit") or 0))
        except (TypeError, ValueError):
            return 0

    def _posted_since(self, profile_id: str, platform: str, day: datetime, video_id: str) -> int:
        done = self.jobs.count_platform_successes(profile_id, platform, day.isoformat(timespec="seconds"))
        running = self._running.get((profile_id, platform), {}).items()
        return done + sum(1 for video, start in running if video != video_id and start >= day.timestamp())

    @staticmethod
    def _day_slot(profile: dict[str, Any], day: datetime) -> float:
        hours = parse_hours(profile.get("publish_hours") or []) or parse_hours(["17:00"])
        return datetime.combine(day.date(), hours[0]).timestamp()

    def check(self, profile: dict[str, Any], job: dict[str, Any], *, at: float | None = None) -> Hold | None:
        """None when the video may start at ``at`` (now by default); otherwise when it may, and why."""
        now = self._clock()
        at = max(now, at or now)
        profile_id, video_id = str(job.get("profile_id") or profile.get("id") or ""), str(job.get("video_id") or "")
        platforms = self._todo(job)
        if not platforms:
            return None
        moment = datetime.fromtimestamp(at)
        midnight = moment.replace(hour=0, minute=0, second=0, microsecond=0)
        with self._lock:
            blocked: dict[str, tuple[float, str]] = {}
            gaps: dict[str, tuple[float, str]] = {}
            for platform in platforms:
                name = NAMES.get(platform, platform)
                left, why = platform_pause.pause_status(profile_id, platform, now=now)
                if now + left > at:
                    blocked[platform] = (now + left, f"{name} đang tạm nghỉ. {why}".strip())
                    continue
                limit = self._limit(profile, platform)
                posted = self._posted_since(profile_id, platform, midnight, video_id) if limit else 0
                if limit and posted >= limit:
                    blocked[platform] = (
                        self._day_slot(profile, midnight + timedelta(days=1)),
                        f"{name} đã đủ {limit} bài hôm nay.",
                    )
                    continue
                gap = upload_cooldown.interval_seconds(profile, platform)
                last = max(
                    [upload_cooldown.last_upload_time(platform, profile_id)]
                    + [start for video, start in self._running.get((profile_id, platform), {}).items() if video != video_id]
                )
                if gap and last and last + gap > at:
                    until = last + upload_cooldown.jittered_interval(gap, rng=self._rng)
                    gaps[platform] = (until, f"{name} cần cách bài trước ít nhất {int(gap // 60)} phút.")
            if len(blocked) == len(platforms):
                until, reason = min(blocked.values())
            elif gaps:
                until, reason = max(gaps.values())
            else:
                return None
            if not job.get("scheduled_at"):  # posted "now": line it up behind the videos already waiting
                until = self._free_slot(profile, job, platforms, until)
            return Hold(until, f"{HOLD_PREFIX} {reason}")

    def _free_slot(self, profile: dict[str, Any], job: dict[str, Any], platforms: tuple[str, ...], until: float) -> float:
        profile_id, video_id = str(job.get("profile_id") or ""), str(job.get("video_id") or "")
        waiting = sorted(
            _epoch(other.get("scheduled_at"))
            for other in self.jobs.list_jobs(include_terminal=False)
            if other.get("status") == "scheduled"
            and str(other.get("profile_id") or "") == profile_id
            and str(other.get("video_id") or "") != video_id
            and set(platforms) & set(self._todo(other))
        )
        gap = max(upload_cooldown.interval_seconds(profile, p) for p in platforms)
        limit = min((self._limit(profile, p) for p in platforms if self._limit(profile, p)), default=0)
        for _ in range(1000):
            near = [t for t in waiting if gap and abs(t - until) < gap]
            if near:
                until = max(near) + upload_cooldown.jittered_interval(gap, rng=self._rng)
                continue
            day = datetime.fromtimestamp(until).replace(hour=0, minute=0, second=0, microsecond=0)
            used = sum(1 for t in waiting if day.timestamp() <= t < (day + timedelta(days=1)).timestamp())
            if limit:
                used += max(self._posted_since(profile_id, p, day, video_id) for p in platforms)
            if limit and used >= limit:
                until = self._day_slot(profile, day + timedelta(days=1))
                continue
            break
        return until

    # -- running uploads ------------------------------------------------------------------------------------------
    def claim(self, profile: dict[str, Any], job: dict[str, Any]) -> Hold | None:
        """``check``, and when the video may start now, count it as running so that two never start together."""
        with self._lock:
            hold = self.check(profile, job)
            if hold is None:
                profile_id, video_id = str(job.get("profile_id") or ""), str(job.get("video_id") or "")
                for platform in self._todo(job):
                    self._running.setdefault((profile_id, platform), {})[video_id] = self._clock()
            return hold

    def release(self, profile_id: str, video_id: str) -> None:
        with self._lock:
            for (owner, _platform), videos in self._running.items():
                if owner == str(profile_id):
                    videos.pop(str(video_id), None)
