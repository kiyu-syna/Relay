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
# After a warning about the account it rests, longer each time another one follows.
REST_KINDS = ("qr", "captcha", "verification", "restricted")
REST_STEPS = (30 * 60, 2 * 3600, 6 * 3600, 24 * 3600)
REST_FORGET_SECONDS = 3 * 24 * 3600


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


def _save(data: dict) -> None:
    path = _file_path()
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception as exc:
        logger.warning("Không thể lưu file tạm dừng nền tảng: %s", exc)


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
        _save(data)


def rest_after_warning(profile_id: str, platform: str, reason: str = "", *, kind: str = "", now: float | None = None) -> float:
    """Rest an account that was asked for a check or restricted; returns until when (epoch)."""
    current = float(now if now is not None else time.time())
    with _LOCK:
        data = _load()
        entry = data.get(_key(profile_id, platform)) or {}
        until = float(entry.get("until_epoch") or 0)
        if until > current:
            return until  # already resting or paused: the same trouble seen twice is one warning
        strikes = int(entry.get("strikes") or 0) if current - until < REST_FORGET_SECONDS else 0
        # A locked or limited account does not come back in half an hour.
        step = min(max(strikes, 2 if kind == "restricted" else 0), len(REST_STEPS) - 1)
        until = current + REST_STEPS[step]
        data[_key(profile_id, platform)] = {
            "until_epoch": until,
            "reason": str(reason or "")[:300],
            "warning": True,
            "strikes": strikes + 1,
        }
        _save(data)
    logger.warning("[Tạm nghỉ] %s của hồ sơ %s nghỉ %s phút sau cảnh báo: %s", platform, profile_id, REST_STEPS[step] // 60, reason)
    return until


def rest_status(profile_id: str, platform: str, now: float | None = None) -> tuple[float, str]:
    """Like ``pause_status`` but only for a rest after a warning, not for a posting limit."""
    with _LOCK:
        entry = _load().get(_key(profile_id, platform)) or {}
    return pause_status(profile_id, platform, now) if entry.get("warning") else (0.0, "")


def end_rest(profile_id: str, platform: str, *, forget: bool = False) -> None:
    """The account works again. ``forget`` (after a real post) also makes the next warning start at the shortest rest."""
    with _LOCK:
        data = _load()
        key = _key(profile_id, platform)
        entry = data.get(key) or {}
        if not entry.get("warning"):
            return
        if forget:
            data.pop(key)
        elif float(entry.get("until_epoch") or 0) <= time.time():
            return
        else:
            entry["until_epoch"] = time.time()
        _save(data)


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
