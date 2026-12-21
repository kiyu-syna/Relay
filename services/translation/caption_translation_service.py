"""Translate video captions through a user-configured OpenAI-compatible API."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

import requests

import core.config as config
from core.utils import logger
from services.browser.windows_secret_service import (
    SecretProtectionError,
    protect_secret,
    unprotect_secret,
)

DEFAULT_PROMPT = (
    "Dịch mô tả video sau sang tiếng Việt tự nhiên. Giữ nguyên hashtag, emoji và "
    "tên riêng. Chỉ trả về bản dịch, không giải thích."
)
REQUEST_TIMEOUT_SECONDS = 60
MAX_SOURCE_CHARS = 4000

_LOCK = threading.RLock()


class TranslationError(RuntimeError):
    pass


class NotConfiguredError(TranslationError):
    """No API key / endpoint / model has been saved in Settings yet."""


def _config_path() -> Path:
    return Path(config.BASE_DIR) / "config" / "ai_translation.json"


def _read() -> dict[str, Any]:
    path = _config_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("Không đọc được cấu hình AI dịch mô tả: %s", exc)
        return {}
    return data if isinstance(data, dict) else {}


def _write(stored: dict[str, Any]) -> None:
    path = _config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(stored, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def get_public_config() -> dict[str, Any]:
    """Return the saved configuration without the API key."""
    stored = _read()
    return {
        "provider": str(stored.get("provider") or "gemini"),
        "model": str(stored.get("model") or ""),
        "endpoint": str(stored.get("endpoint") or ""),
        "has_key": bool(stored.get("api_key_protected")),
        "default_prompt": DEFAULT_PROMPT,
    }


def save_config(
    *, provider: str, model: str, endpoint: str, api_key: str | None
) -> dict[str, Any]:
    """Save settings. An empty ``api_key`` keeps the existing key."""
    provider = str(provider or "").strip()
    model = str(model or "").strip()
    endpoint = str(endpoint or "").strip()
    if not provider or not model or not endpoint:
        raise TranslationError("Cần nhập nhà cung cấp, model và API endpoint.")
    if not endpoint.lower().startswith(("https://", "http://")):
        raise TranslationError("API endpoint phải bắt đầu bằng http:// hoặc https://.")
    with _LOCK:
        stored = _read()
        stored.update({"provider": provider, "model": model, "endpoint": endpoint})
        if api_key and api_key.strip():
            try:
                stored["api_key_protected"] = protect_secret(api_key.strip())
            except SecretProtectionError as exc:
                raise TranslationError(str(exc)) from exc
        _write(stored)
    return get_public_config()


def clear_key() -> dict[str, Any]:
    with _LOCK:
        stored = _read()
        stored.pop("api_key_protected", None)
        _write(stored)
    return get_public_config()


def _extract_text(payload: Any) -> str:
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if isinstance(content, list):
        content = "".join(
            str(part.get("text") or "") for part in content if isinstance(part, dict)
        )
    return str(content or "").strip()


def complete(
    user_text: str,
    system_prompt: str = "",
    *,
    max_chars: int = MAX_SOURCE_CHARS,
    temperature: float = 0.3,
) -> str:
    """Ask the configured OpenAI-compatible API; raises TranslationError when it is unusable."""
    source = str(user_text or "").strip()
    if not source:
        return ""
    stored = _read()
    if not (stored.get("api_key_protected") and stored.get("endpoint") and stored.get("model")):
        raise NotConfiguredError("Chưa cấu hình API AI. Vào Cài đặt, mục API AI để nhập khóa.")
    try:
        api_key = unprotect_secret(str(stored["api_key_protected"]))
    except SecretProtectionError as exc:
        raise TranslationError(str(exc)) from exc

    body = {
        "model": stored["model"],
        "temperature": max(0.0, min(1.5, float(temperature))),
        "messages": [
            *(
                [{"role": "system", "content": str(system_prompt).strip()}]
                if str(system_prompt or "").strip()
                else []
            ),
            {"role": "user", "content": source[:max_chars]},
        ],
    }
    try:
        response = requests.post(
            str(stored["endpoint"]),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=body,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise TranslationError(f"Không kết nối được API AI: {exc.__class__.__name__}") from exc
    if response.status_code >= 400:
        detail = ""
        try:
            error = response.json().get("error")
            detail = str(error.get("message") if isinstance(error, dict) else error or "")
        except (ValueError, AttributeError):
            pass
        raise TranslationError(f"API AI trả lỗi {response.status_code}: {detail[:200]}".strip())
    try:
        translated = _extract_text(response.json())
    except ValueError as exc:
        raise TranslationError("API AI trả về dữ liệu không hợp lệ.") from exc
    if not translated:
        raise TranslationError("API AI không trả về nội dung.")
    return translated


def translate_caption(text: str, prompt: str = "") -> str:
    """Translate ``text`` with the configured API."""
    return complete(text, str(prompt or "").strip() or DEFAULT_PROMPT)


# The languages the browser extension offers, by the code it sends.
LANGUAGES = {
    "vi": "tiếng Việt",
    "en": "tiếng Anh (English)",
    "zh-Hant": "tiếng Trung phồn thể (繁體中文)",
    "th": "tiếng Thái",
    "id": "tiếng Indonesia",
    "ja": "tiếng Nhật",
    "ko": "tiếng Hàn",
    "es": "tiếng Tây Ban Nha",
    "pt": "tiếng Bồ Đào Nha",
}


def translate_to(text: str, language: str) -> str:
    """Translate a video's own description into one of ``LANGUAGES``."""
    name = LANGUAGES.get(str(language or ""))
    if name is None:
        raise TranslationError("Ngôn ngữ dịch không được hỗ trợ.")
    return complete(
        text,
        f"Dịch mô tả video sau sang {name}, tự nhiên như người bản xứ viết trên mạng xã hội. "
        "Giữ nguyên emoji, @tên tài khoản và tên riêng; dịch cả nội dung hashtag và giữ dấu #. "
        "Chỉ trả về bản dịch, không giải thích, không thêm ngoặc kép.",
    )
