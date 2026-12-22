"""Account problems a person has to fix, gathered from every part of Relay.

Channel tracking, publishing, comments and the sign-in check all report here when an account
needs a person: signed out, a verification (QR code, checkpoint), a CAPTCHA, a lock, a posting
limit. Each problem is one alert per profile, platform and part of the app; a new one shows a
Windows notice once, repeats only update it, and it goes away when that part works again.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable

from core.utils import logger


KIND_TITLES = {
    "qr": "cần quét mã QR để xác minh",
    "captcha": "gặp CAPTCHA",
    "verification": "cần xác minh tài khoản",
    "login": "chưa đăng nhập hoặc hết phiên",
    "restricted": "tài khoản bị khóa hoặc hạn chế",
    "limit": "đạt giới hạn của nền tảng",
}
AREA_NAMES = {
    "tracking": "Theo dõi kênh",
    "publish": "Đăng bài",
    "comments": "Bình luận",
    "login_check": "Kiểm tra đăng nhập",
}
PLATFORM_NAMES = {
    "tiktok": "TikTok",
    "douyin": "Douyin",
    "youtube": "YouTube",
    "facebook": "Facebook",
    "instagram": "Instagram",
    "x": "X",
    "threads": "Threads",
}
# Problems a sign-in fixes: a confirmed sign-in or a successful post clears them.
SIGN_IN_KINDS = ("login", "verification", "qr", "captcha")


def classify_issue(message: object) -> str:
    """The kind of account problem a failure message describes, or "" when it is not one."""
    text = str(message or "").casefold()
    if not text:
        return ""
    if "mã qr" in text or "qr code" in text:
        return "qr"
    if "captcha" in text or "xác minh bạn là người" in text:
        return "captcha"
    if any(word in text for word in ("tạm ngưng", "suspended", "đình chỉ", "nghi ngờ hành vi tự động")) or (
        "tài khoản" in text and any(word in text for word in ("bị khóa", "bị khoá", "đang khóa", "đang khoá", "khóa tạm", "hạn chế"))
    ):
        return "restricted"
    if any(word in text for word in ("xác minh", "checkpoint", "/challenge", "two_step", "verify your", "verification")):
        return "verification"
    if any(word in text for word in ("đăng nhập", "hết phiên", "login", "log in", "sign in", "signed out")):
        return "login"
    if any(word in text for word in ("giới hạn đăng", "giới hạn tải", "đạt giới hạn", "daily upload limit", "upload limit", "too many requests", "từ chối vì giới hạn")):
        return "limit"
    return ""


def _default_path() -> Path:
    from core.runtime_paths import state_dir

    return Path(state_dir()) / "account_alerts.json"


def _default_notify(title: str, text: str) -> bool:
    from core.desktop_notice import desktop_notice

    return desktop_notice(title, text)


class AccountAlerts:
    def __init__(
        self,
        path: str | Path | None = None,
        notify: Callable[[str, str], Any] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._path = Path(path) if path else None
        self._notify = notify
        self._clock = clock
        self._lock = threading.RLock()
        self._alerts: dict[str, dict[str, Any]] | None = None
        self._names: Callable[[str], str] | None = None

    # -- storage --------------------------------------------------------------------------------------------------
    @property
    def path(self) -> Path:
        return self._path or _default_path()

    def _load(self) -> dict[str, dict[str, Any]]:
        if self._alerts is None:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self._alerts = {str(key): value for key, value in data.items() if isinstance(value, dict)}
            except (OSError, ValueError):
                self._alerts = {}
        return self._alerts

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._alerts or {}, ensure_ascii=False, indent=1), encoding="utf-8")
            temporary.replace(self.path)
        except OSError as exc:
            logger.warning("Không lưu được danh sách cảnh báo tài khoản: %s", exc)

    def set_profile_names(self, names: Callable[[str], str]) -> None:
        """How to name a profile in notices (``Jett`` rather than ``5``)."""
        self._names = names

    def _profile_name(self, profile_id: str) -> str:
        if self._names is not None:
            try:
                name = str(self._names(profile_id) or "").strip()
                if name:
                    return name
            except Exception:  # noqa: BLE001 - a missing profile is named by its number
                pass
        return f"Hồ sơ {profile_id}"

    # -- reporting ------------------------------------------------------------------------------------------------
    def report(
        self,
        profile_id: object,
        platform: str,
        area: str,
        message: object,
        *,
        kind: str = "",
        notify: bool = True,
    ) -> dict[str, Any] | None:
        """Record a problem; None when ``message`` is not an account problem a person can fix."""
        text = " ".join(str(message or "").split())
        kind = kind or classify_issue(text)
        if kind == "verification" and ("mã qr" in text.casefold() or "qr code" in text.casefold()):
            kind = "qr"
        if kind not in KIND_TITLES:
            return None
        profile_id = str(profile_id or "")
        platform = str(platform or "").casefold()
        key = f"{profile_id}:{platform}:{area}"
        now = self._clock()
        with self._lock:
            alerts = self._load()
            current = alerts.get(key)
            fresh = current is None or current.get("kind") != kind
            if fresh:
                alert = {
                    "id": uuid.uuid4().hex[:12],
                    "key": key,
                    "profile_id": profile_id,
                    "platform": platform,
                    "area": area,
                    "kind": kind,
                    "message": text[:500],
                    "first_at": now,
                    "last_at": now,
                    "count": 1,
                    "muted": False,
                }
                alerts[key] = alert
            else:
                alert = current
                alert.update(message=text[:500], last_at=now, count=int(alert.get("count") or 0) + 1)
            self._save()
            result = dict(alert)
        if fresh and notify:
            self._tell(result)
        return result

    def _tell(self, alert: dict[str, Any]) -> None:
        notify = self._notify or _default_notify
        title = (
            f"{self._profile_name(alert['profile_id'])} · {PLATFORM_NAMES.get(alert['platform'], alert['platform'])}: "
            f"{KIND_TITLES[alert['kind']]}"
        )
        try:
            notify(title, f"{alert['message']} ({AREA_NAMES.get(alert['area'], alert['area'])})")
        except Exception as exc:  # noqa: BLE001 - the alert stays in the app either way
            logger.debug("Không hiện được thông báo Windows: %s", exc)

    def clear(
        self,
        profile_id: object,
        platform: str,
        areas: Iterable[str] | None = None,
        kinds: Iterable[str] | None = None,
    ) -> int:
        """Drop the alerts of one account that the given parts of the app have just shown to be fixed."""
        prefix = f"{profile_id}:{str(platform or '').casefold()}:"
        wanted_areas = set(areas) if areas is not None else None
        wanted_kinds = set(kinds) if kinds is not None else None
        with self._lock:
            alerts = self._load()
            gone = [
                key
                for key, alert in alerts.items()
                if key.startswith(prefix)
                and (wanted_areas is None or alert.get("area") in wanted_areas)
                and (wanted_kinds is None or alert.get("kind") in wanted_kinds)
            ]
            for key in gone:
                alerts.pop(key, None)
            if gone:
                self._save()
        return len(gone)

    def dismiss(self, alert_id: str) -> bool:
        """Hide an alert until it is fixed; failing the same way again does not bring it back."""
        with self._lock:
            for alert in self._load().values():
                if alert.get("id") == alert_id:
                    alert["muted"] = True
                    self._save()
                    return True
        return False

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            alerts = [dict(alert) for alert in self._load().values()]
        alerts.sort(key=lambda alert: float(alert.get("last_at") or 0), reverse=True)
        for alert in alerts:
            alert["title"] = KIND_TITLES.get(alert.get("kind"), "")
            alert["area_name"] = AREA_NAMES.get(alert.get("area"), alert.get("area"))
            alert["profile_name"] = self._profile_name(str(alert.get("profile_id") or ""))
        return alerts


ALERTS = AccountAlerts()


def report_account_issue(profile_id, platform, area, message, **kwargs) -> dict[str, Any] | None:
    """``ALERTS.report`` that never raises into the caller's own work."""
    try:
        return ALERTS.report(profile_id, platform, area, message, **kwargs)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Không ghi được cảnh báo tài khoản: %s", exc)
        return None


def clear_account_issue(profile_id, platform, areas=None, kinds=None) -> None:
    try:
        ALERTS.clear(profile_id, platform, areas=areas, kinds=kinds)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Không xoá được cảnh báo tài khoản: %s", exc)
