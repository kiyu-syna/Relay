"""Pure scheduling logic for the Publish Center calendar.

Nothing here touches files, the network or the browser, so the same rules drive the preview and
the real scheduling and are easy to test. Times are timezone-aware datetimes; "day" means the
local calendar day of the machine running Relay.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable

HOUR_PATTERN = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
# A slot closer than this to "now" is skipped: the backend refuses times that near.
MIN_LEAD = timedelta(minutes=3)
MAX_GAP_SHIFT_STEPS = 60
MAX_JITTER_MINUTES = 120
# Posts of one profile closer than this share the same small first audience on most platforms.
SOFT_MIN_GAP = timedelta(hours=2)


def parse_hours(values: Iterable[Any]) -> list[time]:
    """Valid "HH:MM" strings as sorted, de-duplicated times; anything else is ignored."""
    found: set[time] = set()
    for value in values or ():
        match = HOUR_PATTERN.match(str(value or "").strip())
        if match:
            found.add(time(int(match.group(1)), int(match.group(2))))
    return sorted(found)


def format_hours(values: Iterable[time]) -> list[str]:
    return [f"{value.hour:02d}:{value.minute:02d}" for value in values]


def spread_hours(count: int, start: str = "10:00", end: str = "21:00") -> list[time]:
    """``count`` times spread evenly from ``start`` to ``end`` (one time: ``start``)."""
    count = max(1, int(count))
    parsed = parse_hours([start, end])
    if len(parsed) < 2:
        parsed = [time(10, 0), time(21, 0)]
    first = parsed[0].hour * 60 + parsed[0].minute
    last = parsed[-1].hour * 60 + parsed[-1].minute
    if count == 1:
        return [time(first // 60, first % 60)]
    step = (last - first) / (count - 1)
    minutes = sorted({round(first + step * index) for index in range(count)})
    return [time(value // 60, value % 60) for value in minutes]


@dataclass(frozen=True)
class PlannedPost:
    """A post that already exists on the calendar (scheduled or published)."""

    profile_id: str
    when: datetime


@dataclass
class PlanResult:
    assignments: list[dict[str, Any]] = field(default_factory=list)
    unplaced: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _local(value: datetime) -> datetime:
    return value.astimezone()


def _local_day(value: datetime) -> date:
    return _local(value).date()


def _jittered(candidate: datetime, minutes: int, rng: random.Random) -> datetime:
    """``candidate`` moved by up to ``minutes`` either way, staying on the same local day."""
    if minutes <= 0:
        return candidate
    shifted = candidate + timedelta(minutes=rng.randint(-minutes, minutes))
    return shifted if _local_day(shifted) == _local_day(candidate) else candidate


def _shift_for_gap(
    candidate: datetime,
    taken: list[datetime],
    gap: timedelta,
    day: date,
) -> datetime | None:
    """Move ``candidate`` later until it is ``gap`` away from every taken post; None if the day runs out."""
    if gap <= timedelta(0):
        return candidate
    current = candidate
    for _ in range(MAX_GAP_SHIFT_STEPS):
        conflicts = [moment for moment in taken if abs(current - moment) < gap]
        if not conflicts:
            return current if _local_day(current) == day else None
        current = max(conflicts) + gap
        if _local_day(current) != day:
            return None
    return None


def plan_schedule(
    videos: list[dict[str, str]],
    *,
    start_day: date,
    now: datetime,
    per_day: int = 1,
    day_step: int = 1,
    hours: Iterable[Any] = (),
    window_start: str = "10:00",
    window_end: str = "21:00",
    daily_caps: dict[str, int] | None = None,
    min_gaps: dict[str, int] | None = None,
    existing: Iterable[PlannedPost] = (),
    max_days: int = 400,
    jitter_minutes: int = 0,
    seed: str = "",
) -> PlanResult:
    """Spread ``videos`` over the calendar, one profile at a time, in the order given.

    ``hours`` are the times of day to use; without them ``per_day`` times are spread across the
    window. A day never gets more posts than the profile's daily cap (counting posts already on
    the calendar), posts of one profile stay ``min_gaps`` minutes apart, and slots that are in the
    past or about to start are skipped.

    ``jitter_minutes`` moves every slot by a random amount of up to that many minutes either way
    (never onto another day), so posts do not land on the same minute every day. The shift comes
    from ``seed`` and the video, so the same input always gives the same plan.
    """
    per_day = max(1, int(per_day))
    jitter_minutes = min(max(0, int(jitter_minutes)), MAX_JITTER_MINUTES)
    day_step = max(1, int(day_step))
    caps = daily_caps or {}
    gaps = min_gaps or {}
    result = PlanResult()

    explicit = parse_hours(hours)
    if explicit and len(explicit) < per_day:
        result.warnings.append(
            f"Chỉ có {len(explicit)} khung giờ nên mỗi ngày đăng tối đa {len(explicit)} video."
        )
    slot_times = explicit[:per_day] if explicit else spread_hours(per_day, window_start, window_end)
    if len(slot_times) > 1:
        minutes = [slot.hour * 60 + slot.minute for slot in slot_times]
        if timedelta(minutes=min(b - a for a, b in zip(minutes, minutes[1:]))) < SOFT_MIN_GAP:
            result.warnings.append(
                "Hai khung giờ trong ngày cách nhau dưới 2 giờ: các video sẽ chia nhau cùng nhóm người xem ban đầu."
            )

    by_profile: dict[str, list[dict[str, str]]] = {}
    for video in videos:
        by_profile.setdefault(str(video["profile_id"]), []).append(video)

    placed: dict[tuple[str, str], dict[str, Any]] = {}
    for profile_id, queue in by_profile.items():
        cap = max(0, int(caps.get(profile_id) or 0))
        gap = timedelta(minutes=max(0, int(gaps.get(profile_id) or 0)))
        taken = [post.when for post in existing if post.profile_id == profile_id]
        per_date: dict[date, int] = {}
        for moment in taken:
            per_date[_local_day(moment)] = per_date.get(_local_day(moment), 0) + 1
        notified_full: set[date] = set()

        index = 0
        day = start_day
        offset = 0
        while index < len(queue) and offset < max_days:
            already = per_date.get(day, 0)
            room = per_day if cap <= 0 else min(per_day, cap - already)
            if room <= 0:
                if day not in notified_full:
                    notified_full.add(day)
                    result.warnings.append(
                        f"Hồ sơ {profile_id}: ngày {day.strftime('%d/%m')} đã đủ {cap} video, bỏ qua."
                    )
            else:
                placed_today = 0
                for slot in slot_times:
                    if placed_today >= room or index >= len(queue):
                        break
                    candidate = datetime.combine(day, slot).astimezone()
                    if jitter_minutes:
                        rng = random.Random(f"{seed}|{profile_id}|{queue[index]['video_id']}")
                        candidate = _jittered(candidate, jitter_minutes, rng)
                    if candidate < now + MIN_LEAD:
                        continue
                    final = _shift_for_gap(candidate, taken, gap, day)
                    if final is None or final < now + MIN_LEAD:
                        continue
                    video = queue[index]
                    index += 1
                    taken.append(final)
                    per_date[day] = per_date.get(day, 0) + 1
                    placed_today += 1
                    placed[(profile_id, str(video["video_id"]))] = {
                        "profile_id": profile_id,
                        "video_id": str(video["video_id"]),
                        "scheduled_at": final.astimezone().isoformat(timespec="seconds"),
                        "local_date": day.isoformat(),
                    }
            day += timedelta(days=day_step)
            offset += day_step

        for video in queue[index:]:
            result.unplaced.append({"profile_id": profile_id, "video_id": str(video["video_id"])})

    # keep the order the caller gave
    for video in videos:
        entry = placed.get((str(video["profile_id"]), str(video["video_id"])))
        if entry:
            result.assignments.append(entry)
    if result.unplaced:
        result.warnings.append(
            f"{len(result.unplaced)} video chưa xếp được trong {max_days} ngày tới (kiểm tra giới hạn mỗi ngày)."
        )
    return result
