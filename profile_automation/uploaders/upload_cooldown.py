"""Minimum gap between two uploads of the same profile to the same platform."""

from __future__ import annotations

import json
import random
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from core.runtime_paths import profile_state_dir
from core.utils import logger
from services.browser import shared_browser_pump
from services.runtime.workload_coordinator import WorkloadCancelled

_LOCK = threading.RLock()
PLATFORM_NAMES = {"tiktok": "TikTok", "facebook": "Facebook", "youtube": "YouTube", "x": "X", "instagram": "Instagram", "threads": "Threads"}
DEFAULT_INTERVAL_MINUTES = {"tiktok": 10, "facebook": 0, "youtube": 0, "x": 0, "instagram": 0, "threads": 0}
# What an account starts with. A person can change both, also to 0 (no limit): see ``apply_pace_defaults``.
PACE_GAP_MINUTES = 60
PACE_DAILY_LIMIT = 5
# Extra wait on top of the configured gap, up to this share of it, so uploads do not run on a metronome.
INTERVAL_JITTER = 0.25


def _file_path(platform: str) -> Path:
    target_dir = profile_state_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir / f"{platform}_upload_cooldown.json"  # tiktok keeps its original file


def _load(platform: str) -> dict[str, Any]:
    path = _file_path(platform)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("Không thể đọc file giãn cách %s: %s", PLATFORM_NAMES.get(platform, platform), exc)
        return {}


def _save(platform: str, data: dict[str, Any]) -> None:
    path = _file_path(platform)
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception as exc:
        logger.warning("Không thể lưu file giãn cách %s: %s", PLATFORM_NAMES.get(platform, platform), exc)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def apply_pace_defaults(profile: dict) -> dict:
    """Give a profile the starting gap and daily limit, once: ``posting_pace`` marks a profile that has had them.

    Values somebody chose stay. Before the mark, 0 (and TikTok's 10 minutes) only meant "never set".
    """
    if profile.get("posting_pace"):
        return profile
    for platform, old_gap in DEFAULT_INTERVAL_MINUTES.items():
        section = dict(profile.get(platform) or {})
        if str(section.get("min_interval_minutes") or 0) in {"0", str(old_gap)}:
            section["min_interval_minutes"] = PACE_GAP_MINUTES
        if not section.get("daily_limit"):
            section["daily_limit"] = PACE_DAILY_LIMIT
        profile[platform] = section
    profile["posting_pace"] = 1
    return profile


def interval_seconds(profile: dict, platform: str) -> float:
    """Configured gap in seconds; 0 means no gap for this platform."""
    raw = (profile.get(platform) or {}).get("min_interval_minutes", DEFAULT_INTERVAL_MINUTES.get(platform, 0))
    try:
        minutes = float(raw)
    except (TypeError, ValueError):
        minutes = float(DEFAULT_INTERVAL_MINUTES.get(platform, 0))
    if minutes <= 0:
        return 0.0
    return max(10.0, minutes * 60.0)


def jittered_interval(seconds: float, jitter: float = INTERVAL_JITTER, rng: random.Random | None = None) -> float:
    """``seconds`` plus a random extra of up to ``jitter`` times it; the configured gap is never shortened."""
    if seconds <= 0 or jitter <= 0:
        return max(0.0, float(seconds))
    return float(seconds) * (1.0 + (rng or random).uniform(0.0, jitter))


def record_upload(platform: str, account_id: str, timestamp: float | None = None) -> None:
    key = str(account_id or "default").strip()
    ts = float(timestamp if timestamp is not None else time.time())
    with _LOCK:
        data = _load(platform)
        data[key] = {
            "last_upload_epoch": ts,
            "last_upload_iso": datetime.fromtimestamp(ts).isoformat(timespec="seconds"),
        }
        _save(platform, data)
    logger.info(
        "[%s Cooldown] Đã ghi nhận mốc đăng cho Profile %s: %s.",
        PLATFORM_NAMES.get(platform, platform),
        key,
        datetime.fromtimestamp(ts).strftime("%H:%M:%S %d/%m/%Y"),
    )


def last_upload_time(platform: str, account_id: str) -> float:
    key = str(account_id or "default").strip()
    with _LOCK:
        record = _load(platform).get(key)
    if isinstance(record, dict):
        return float(record.get("last_upload_epoch") or 0.0)
    if isinstance(record, (int, float)):
        return float(record)
    return 0.0


def remaining_cooldown(platform: str, account_id: str, min_interval_seconds: float) -> float:
    if min_interval_seconds <= 0:
        return 0.0
    last = last_upload_time(platform, account_id)
    if last <= 0:
        return 0.0
    return max(0.0, float(min_interval_seconds) - (time.time() - last))


def wait_for_cooldown(
    platform: str,
    account_id: str,
    min_interval_seconds: float,
    cancel_event: threading.Event | None = None,
    on_wait_progress: Callable[[float], None] | None = None,
) -> float:
    """Wait until the gap has passed; raises WorkloadCancelled if cancelled. Returns seconds waited."""
    name = PLATFORM_NAMES.get(platform, platform)
    key = str(account_id or "default").strip()
    remaining = remaining_cooldown(platform, key, min_interval_seconds)
    if remaining <= 0:
        return 0.0
    logger.info(
        "[%s Cooldown][Profile %s] Giãn cách giữa các lần đăng: cần chờ thêm %.1f phút (%d giây).",
        name,
        key,
        remaining / 60.0,
        int(remaining),
    )
    if on_wait_progress:
        on_wait_progress(remaining)
    waited = 0.0
    last_log = time.monotonic()
    while remaining > 0:
        if cancel_event is not None and cancel_event.is_set():
            raise WorkloadCancelled(f"Đã hủy chờ giãn cách đăng {name} cho Profile {key}.")
        step = min(remaining, 1.0)
        shared_browser_pump.sleep(step)  # also raises when the job is stopped
        waited += step
        remaining = remaining_cooldown(platform, key, min_interval_seconds)
        if on_wait_progress:
            on_wait_progress(remaining)
        if time.monotonic() - last_log >= 60.0 and remaining > 5.0:
            logger.info(
                "[%s Cooldown][Profile %s] Vẫn đang chờ giãn cách: còn %.1f phút (%d giây)...",
                name,
                key,
                remaining / 60.0,
                int(remaining),
            )
            last_log = time.monotonic()
    logger.info(
        "[%s Cooldown][Profile %s] Đã chờ xong %.1f phút. Bắt đầu đăng %s.",
        name,
        key,
        waited / 60.0,
        name,
    )
    return waited


async def await_cooldown(
    platform: str,
    account_id: str,
    min_interval_seconds: float,
    cancel_event: threading.Event | None = None,
    on_wait_progress: Callable[[float], None] | None = None,
) -> float:
    """``wait_for_cooldown`` for async uploaders: the wait never blocks the event loop other uploads run on."""
    import asyncio

    from services.browser import async_wait

    name = PLATFORM_NAMES.get(platform, platform)
    key = str(account_id or "default").strip()
    remaining = await asyncio.to_thread(remaining_cooldown, platform, key, min_interval_seconds)
    if remaining <= 0:
        return 0.0
    logger.info(
        "[%s Cooldown][Profile %s] Giãn cách giữa các lần đăng: cần chờ thêm %.1f phút (%d giây).",
        name, key, remaining / 60.0, int(remaining),
    )
    if on_wait_progress:
        on_wait_progress(remaining)
    waited = 0.0
    last_log = time.monotonic()
    while remaining > 0:
        if cancel_event is not None and cancel_event.is_set():
            raise WorkloadCancelled(f"Đã hủy chờ giãn cách đăng {name} cho Profile {key}.")
        step = min(remaining, 1.0)
        await async_wait.sleep(step)  # also raises when the job is stopped
        waited += step
        remaining = await asyncio.to_thread(remaining_cooldown, platform, key, min_interval_seconds)
        if on_wait_progress:
            on_wait_progress(remaining)
        if time.monotonic() - last_log >= 60.0 and remaining > 5.0:
            logger.info(
                "[%s Cooldown][Profile %s] Vẫn đang chờ giãn cách: còn %.1f phút (%d giây)...",
                name, key, remaining / 60.0, int(remaining),
            )
            last_log = time.monotonic()
    logger.info(
        "[%s Cooldown][Profile %s] Đã chờ xong %.1f phút. Bắt đầu đăng %s.", name, key, waited / 60.0, name
    )
    return waited


def clear_cooldown(platform: str, account_id: str | None = None) -> None:
    with _LOCK:
        if account_id is None:
            _save(platform, {})
        else:
            data = _load(platform)
            data.pop(str(account_id).strip(), None)
            _save(platform, data)
