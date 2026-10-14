"""A platform paused for one profile after it refused uploads (e.g. daily upload limit reached)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from core.runtime_paths import profile_state_dir
from core.utils import logger

_LOCK = threading.RLock()
DEFAULT_PAUSE_SECONDS = 24 * 3600 + 15 * 60  # YouTube resets after 24 hours; add a margin


def _file_path() -> Path:
    target_dir = profile_state_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir / "platform_pauses.json"


def _load() -> dict:
    path = _file_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("Không thể đọc file tạm dừng nền tảng: %s", exc)
        return {}


def _key(profile_id: str, platform: str) -> str:
    return f"{str(profile_id or 'default').strip()}:{str(platform or '').strip().lower()}"


def pause_platform(
    profile_id: str,
    platform: str,
    seconds: float = DEFAULT_PAUSE_SECONDS,
    reason: str = "",
    now: float | None = None,
) -> None:
    started = float(now if now is not None else time.time())
    with _LOCK:
        data = _load()
        data[_key(profile_id, platform)] = {
            "until_epoch": started + max(0.0, float(seconds)),
            "reason": str(reason or ""),
        }
        path = _file_path()
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        except Exception as exc:
            logger.warning("Không thể lưu file tạm dừng nền tảng: %s", exc)


def pause_status(profile_id: str, platform: str, now: float | None = None) -> tuple[float, str]:
    """Return (seconds left, reason); (0, "") when the platform is not paused."""
    current = float(now if now is not None else time.time())
    with _LOCK:
        entry = _load().get(_key(profile_id, platform)) or {}
    try:
        remaining = float(entry.get("until_epoch") or 0) - current
    except (TypeError, ValueError):
        return 0.0, ""
    if remaining <= 0:
        return 0.0, ""
    return remaining, str(entry.get("reason") or "")


def clear_pause(profile_id: str, platform: str) -> None:
    with _LOCK:
        data = _load()
        if data.pop(_key(profile_id, platform), None) is None:
            return
        path = _file_path()
        try:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            logger.warning("Không thể lưu file tạm dừng nền tảng: %s", exc)
