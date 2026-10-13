from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from core.runtime_paths import profile_state_dir
from core.utils import logger
from services.runtime.workload_coordinator import WorkloadCancelled

_COOLDOWN_LOCK = threading.RLock()
DEFAULT_TIKTOK_COOLDOWN_SECONDS = 600.0  # 10 minutes default


def _cooldown_file_path() -> Path:
    target_dir = profile_state_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir / "tiktok_upload_cooldown.json"


def _load_cooldown_data() -> dict[str, Any]:
    file_path = _cooldown_file_path()
    if not file_path.is_file():
        return {}
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception as exc:
        logger.warning("Không thể đọc file cooldown TikTok: %s", exc)
    return {}


def _save_cooldown_data(data: dict[str, Any]) -> None:
    file_path = _cooldown_file_path()
    tmp_path = file_path.with_suffix(".tmp")
    try:
        tmp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(file_path)
    except Exception as exc:
        logger.warning("Không thể lưu file cooldown TikTok: %s", exc)
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


def record_tiktok_upload(account_id: str, timestamp: float | None = None) -> None:
    """Record that a TikTok upload was successfully completed for the given account/profile."""
    key = str(account_id or "default").strip()
    ts = float(timestamp if timestamp is not None else time.time())
    with _COOLDOWN_LOCK:
        data = _load_cooldown_data()
        data[key] = {
            "last_upload_epoch": ts,
            "last_upload_iso": datetime.fromtimestamp(ts).isoformat(timespec="seconds"),
        }
        _save_cooldown_data(data)
    logger.info(
        "[TikTok Cooldown] Đã ghi nhận mốc đăng cho Profile %s: %s.",
        key,
        datetime.fromtimestamp(ts).strftime("%H:%M:%S %d/%m/%Y"),
    )


def get_tiktok_last_upload_time(account_id: str) -> float:
    """Return the epoch timestamp of the last TikTok upload, or 0.0 if none recorded."""
    key = str(account_id or "default").strip()
    with _COOLDOWN_LOCK:
        data = _load_cooldown_data()
        record = data.get(key)
        if isinstance(record, dict):
            return float(record.get("last_upload_epoch") or 0.0)
        if isinstance(record, (int, float)):
            return float(record)
    return 0.0


def get_tiktok_remaining_cooldown(
    account_id: str,
    min_interval_seconds: float = DEFAULT_TIKTOK_COOLDOWN_SECONDS,
) -> float:
    """Return the remaining cooldown in seconds before the next TikTok upload is permitted."""
    last_ts = get_tiktok_last_upload_time(account_id)
    if last_ts <= 0:
        return 0.0
    elapsed = time.time() - last_ts
    remaining = float(min_interval_seconds) - elapsed
    return max(0.0, remaining)


def wait_for_tiktok_cooldown(
    account_id: str,
    min_interval_seconds: float = DEFAULT_TIKTOK_COOLDOWN_SECONDS,
    cancel_event: threading.Event | None = None,
    on_wait_progress: Callable[[float], None] | None = None,
) -> float:
    """Wait until the cooldown period has expired for this account.

    Respects cancel_event if provided. Raises WorkloadCancelled if cancelled.
    Returns the total seconds waited.
    """
    key = str(account_id or "default").strip()
    remaining = get_tiktok_remaining_cooldown(key, min_interval_seconds)
    if remaining <= 0:
        return 0.0

    waited = 0.0
    minutes_left = remaining / 60.0
    logger.info(
        "[TikTok Cooldown][Profile %s] Giãn cách an toàn giữa các lần đăng: cần chờ thêm %.1f phút (%d giây) để tránh shadow ban.",
        key,
        minutes_left,
        int(remaining),
    )
    if on_wait_progress:
        on_wait_progress(remaining)

    last_log_time = time.monotonic()
    while remaining > 0:
        if cancel_event is not None and cancel_event.is_set():
            raise WorkloadCancelled(
                f"Đã hủy chờ cooldown đăng TikTok cho Profile {key}."
            )

        sleep_duration = min(remaining, 1.0)
        time.sleep(sleep_duration)
        waited += sleep_duration
        remaining = get_tiktok_remaining_cooldown(key, min_interval_seconds)

        if on_wait_progress:
            on_wait_progress(remaining)

        # Log reminder every 60 seconds of waiting
        if time.monotonic() - last_log_time >= 60.0 and remaining > 5.0:
            logger.info(
                "[TikTok Cooldown][Profile %s] Vẫn đang chờ giãn cách an toàn: còn %.1f phút (%d giây)...",
                key,
                remaining / 60.0,
                int(remaining),
            )
            last_log_time = time.monotonic()

    logger.info(
        "[TikTok Cooldown][Profile %s] Cooldown hoàn tất sau khi chờ %.1f phút. Bắt đầu đăng TikTok!",
        key,
        waited / 60.0,
    )
    return waited


def clear_tiktok_cooldown(account_id: str | None = None) -> None:
    """Clear cooldown records (useful for testing or manual reset)."""
    with _COOLDOWN_LOCK:
        if account_id is None:
            _save_cooldown_data({})
        else:
            data = _load_cooldown_data()
            data.pop(str(account_id).strip(), None)
            _save_cooldown_data(data)
