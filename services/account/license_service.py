"""The account Relay is used with, and whether it may publish.

Without a licence server (the address left empty) there is no account and nothing is locked.
The sign-in and the last answer are kept encrypted for this Windows user, so Relay keeps
working for a few days when the server cannot be reached.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

import requests

from core.runtime_paths import state_dir
from core.utils import logger

# The environment variable RELAY_LICENSE_SERVER overrides it; empty turns accounts off.
LICENSE_SERVER = "https://dynacut-worker-serverless-1987.dynacut.workers.dev"
RECHECK_SECONDS = 6 * 3600
RETRY_SECONDS = 300
USABLE = {"pro", "trial"}


class LicenseError(RuntimeError):
    """Relay may not publish with this account, or the account request failed."""


def device_id() -> str:
    """The same for this Windows installation after Relay is reinstalled."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            guid = str(winreg.QueryValueEx(key, "MachineGuid")[0])
    except (ImportError, OSError):
        guid = platform.node()
    return "relay-" + hashlib.sha256(f"relay:{guid}".encode()).hexdigest()[:32]


def _dpapi(data: bytes, protect: bool) -> bytes:
    if os.name != "nt":
        return data
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    buffer = ctypes.create_string_buffer(data, len(data))
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = Blob()
    crypt = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not crypt(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result)):
        raise OSError("Windows could not protect the account file.")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(result.data)


def _time(value) -> float:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


class LicenseService:
    def __init__(self, server: str | None = None, path: Path | None = None, post=requests.post, clock=time.time):
        self._server = server
        self._path = path
        self._post = post
        self._clock = clock
        self._lock = threading.RLock()
        self._pending_state = ""
        self._tried_at = 0.0

    @property
    def server(self) -> str:
        chosen = self._server if self._server is not None else os.environ.get("RELAY_LICENSE_SERVER", LICENSE_SERVER)
        return str(chosen or "").rstrip("/")

    @property
    def path(self) -> Path:
        return self._path or state_dir() / "account.dat"

    def _load(self) -> dict:
        try:
            return json.loads(_dpapi(self.path.read_bytes(), protect=False))
        except (OSError, ValueError):
            return {}

    def _save(self, record: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_bytes(_dpapi(json.dumps(record).encode(), protect=True))
        os.replace(temporary, self.path)

    def _forget(self) -> None:
        self.path.unlink(missing_ok=True)

    def sign_in_url(self, port: int) -> str:
        if not self.server:
            raise LicenseError("Bản này chưa bật tài khoản.")
        with self._lock:
            self._pending_state = secrets.token_urlsafe(32)
            query = urlencode({
                "app": "relay", "port": int(port), "client_state": self._pending_state,
                "device_id": device_id(), "device_name": platform.node()[:64],
            })
        return f"{self.server}/auth/google?{query}"

    def complete_sign_in(self, token: str, state: str) -> dict:
        """The browser coming back. Only the sign-in this program started is taken."""
        with self._lock:
            if not self._pending_state or not secrets.compare_digest(state.encode(), self._pending_state.encode()):
                raise LicenseError("Phiên đăng nhập không khớp. Hãy bấm đăng nhập lại trong Relay.")
            if not token.startswith("dynasub_sess_"):
                raise LicenseError("Máy chủ trả về phiên đăng nhập không hợp lệ.")
            self._pending_state = ""
            if not self._ask({"token": token}):
                raise LicenseError("Không kiểm tra được tài khoản. Hãy thử đăng nhập lại.")
        return self.status()

    def _ask(self, record: dict) -> bool:
        """Asks the server about the signed-in account. False when it could not be reached."""
        self._tried_at = self._clock()
        try:
            response = self._post(f"{self.server}/api/relay/license", json={
                "token": record["token"], "device_id": device_id(), "device_name": platform.node()[:64],
            }, timeout=10)
            if response.status_code in (401, 403):
                self._forget()
                return True
            response.raise_for_status()
            body = response.json()
            record = {"token": record["token"], "user": body["user"], "license": body["license"], "plans": body.get("plans") or [], "checked_at": self._clock()}
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            logger.warning("[Tài khoản] Không hỏi được máy chủ: %s", type(exc).__name__)
            return False
        self._save(record)
        return True

    def status(self, refresh: bool = False) -> dict:
        if not self.server:
            return {"required": False, "can_publish": True, "signed_in": False}
        with self._lock:
            record = self._load()
            now = self._clock()
            due = now - float(record.get("checked_at") or 0) > RECHECK_SECONDS or not self._usable(record, now)
            if record.get("token") and (refresh or (due and now - self._tried_at > RETRY_SECONDS)):
                self._ask(record)
                record = self._load()
            license_ = record.get("license") or {}
            usable = self._usable(record, self._clock())
            state = str(license_.get("status") or "signed_out")
            if state in USABLE and not usable:
                state = "offline"
            return {
                "required": True,
                "can_publish": usable,
                "signed_in": bool(record.get("token")),
                "status": state,
                "expires_at": license_.get("expires_at"),
                "device_limit": license_.get("device_limit"),
                "email": (record.get("user") or {}).get("email", ""),
                "plans": record.get("plans") or [],
            }

    @staticmethod
    def _usable(record: dict, now: float) -> bool:
        license_ = record.get("license") or {}
        # A clock set back to before the last check does not stretch the offline days.
        if now < float(record.get("checked_at") or 0) - 86400:
            return False
        return license_.get("status") in USABLE and now < _time(license_.get("offline_until"))

    def checkout_url(self, plan_code: str) -> str:
        """A payment page for one of the plans the server listed. The price is the server's."""
        with self._lock:
            token = self._load().get("token")
        if not token or not self.server:
            raise LicenseError("Hãy đăng nhập trước khi mua gói.")
        try:
            response = self._post(f"{self.server}/api/relay/order", json={
                "token": token, "device_id": device_id(), "plan_code": plan_code,
            }, timeout=30)
            body = response.json()
            url = str((body.get("order") or {}).get("checkout_url") or "")
        except (requests.RequestException, ValueError, AttributeError) as exc:
            raise LicenseError("Không kết nối được máy chủ thanh toán. Hãy thử lại.") from exc
        if not url.startswith("https://"):
            raise LicenseError(str((body.get("error") or {}).get("message") or body.get("detail") or "Không tạo được đơn thanh toán."))
        return url

    def sign_out(self) -> None:
        with self._lock:
            token = self._load().get("token")
            self._forget()
        if token and self.server:
            try:
                self._post(f"{self.server}/api/relay/sign-out", json={"token": token, "device_id": device_id()}, timeout=10)
            except requests.RequestException:
                pass

    def ensure_can_publish(self) -> None:
        status = self.status()
        if status["can_publish"]:
            return
        raise LicenseError({
            "signed_out": "Hãy đăng nhập tài khoản trong Cài đặt để đăng video.",
            "expired": "Gói Relay đã hết hạn. Gia hạn trong Cài đặt rồi bấm Thử lại.",
            "device_limit": "Tài khoản đã dùng đủ số máy. Đăng xuất ở máy khác rồi bấm Thử lại.",
        }.get(status["status"], "Chưa kiểm tra được gói Relay. Hãy kết nối mạng rồi bấm Thử lại."))


license_service = LicenseService()
