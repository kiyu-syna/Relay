"""TikTok-named entry points of the generic upload cooldown (kept for existing callers)."""

from __future__ import annotations

import threading
from typing import Callable

from profile_automation.uploaders import upload_cooldown

DEFAULT_TIKTOK_COOLDOWN_SECONDS = 600.0  # 10 minutes default


def record_tiktok_upload(account_id: str, timestamp: float | None = None) -> None:
    upload_cooldown.record_upload("tiktok", account_id, timestamp)


def get_tiktok_last_upload_time(account_id: str) -> float:
    return upload_cooldown.last_upload_time("tiktok", account_id)


def get_tiktok_remaining_cooldown(
    account_id: str,
    min_interval_seconds: float = DEFAULT_TIKTOK_COOLDOWN_SECONDS,
) -> float:
    return upload_cooldown.remaining_cooldown("tiktok", account_id, min_interval_seconds)


def wait_for_tiktok_cooldown(
    account_id: str,
    min_interval_seconds: float = DEFAULT_TIKTOK_COOLDOWN_SECONDS,
    cancel_event: threading.Event | None = None,
    on_wait_progress: Callable[[float], None] | None = None,
) -> float:
    return upload_cooldown.wait_for_cooldown(
        "tiktok", account_id, min_interval_seconds, cancel_event, on_wait_progress
    )


def clear_tiktok_cooldown(account_id: str | None = None) -> None:
    upload_cooldown.clear_cooldown("tiktok", account_id)
