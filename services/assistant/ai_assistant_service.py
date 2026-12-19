"""AI caption generation through the API saved in Settings."""

from __future__ import annotations

import json
import re
from typing import Any

from services.translation import caption_translation_service as configured_api


def _unwrap_caption_text(value: Any) -> str:
    caption = str(value or "").strip()
    decoder = json.JSONDecoder()
    for _ in range(4):
        if caption.startswith("```") and caption.endswith("```"):
            caption = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", caption)
            caption = re.sub(r"\s*```$", "", caption).strip()

        parsed: Any = None
        try:
            parsed = json.loads(caption)
        except (json.JSONDecodeError, TypeError):
            if caption.startswith(("{", "[", '"')):
                try:
                    parsed, _end = decoder.raw_decode(caption)
                except json.JSONDecodeError:
                    parsed = None

        if isinstance(parsed, dict):
            nested = next(
                (
                    parsed.get(key)
                    for key in ("caption", "reply", "content", "output")
                    if isinstance(parsed.get(key), str) and parsed.get(key).strip()
                ),
                None,
            )
            if nested is None:
                break
            caption = nested.strip()
            continue
        if isinstance(parsed, str):
            caption = parsed.strip()
            continue
        break
    return caption


class AiAssistantError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 503, retry_after: int | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


class AiAssistantService:
    def _ask_configured_api(self, prompt: str) -> dict[str, Any]:
        """Run one prompt through the API saved in Settings (Cài đặt, API AI)."""
        try:
            reply = configured_api.complete(prompt, max_chars=12000)
        except configured_api.NotConfiguredError as exc:
            raise AiAssistantError(str(exc), status_code=400) from exc
        except configured_api.TranslationError as exc:
            raise AiAssistantError(str(exc), status_code=502) from exc
        info = configured_api.get_public_config()
        return {"reply": reply, "provider": info["provider"], "model": info["model"]}

    def generate_caption(
        self,
        *,
        original_description: str,
        instruction: str,
        video_label: str = "",
    ) -> dict[str, Any]:
        user_instruction = str(instruction or "").strip()
        source = str(original_description or "").strip()
        label = str(video_label or "").strip()
        prompt = (
            "Bạn đang viết mô tả để đăng một video lên mạng xã hội.\n"
            "Hãy tạo đúng MỘT mô tả hoàn chỉnh, tự nhiên và phù hợp riêng cho video này.\n"
            "Bắt buộc dựa trên MÔ TẢ GỐC bên dưới: giữ đúng nội dung, ý chính và thông tin của nó, "
            "chỉ viết lại theo yêu cầu của người dùng; không bịa thêm chi tiết không có trong mô tả gốc.\n"
            "Không giải thích, không dùng dấu ngoặc kép bao quanh, không thêm tiêu đề như "
            "'Mô tả:' và chỉ trả về nội dung mô tả cuối cùng.\n"
            f"Tên/ID video: {label or 'Không có'}\n"
            f"Yêu cầu của người dùng: {user_instruction or 'Viết lại hấp dẫn, ngắn gọn và giữ các hashtag quan trọng.'}\n"
            f"Mô tả gốc của video:\n{source or '(Không có mô tả gốc; hãy dựa vào tên video và yêu cầu người dùng.)'}"
        )
        result = self._ask_configured_api(prompt[:12000])
        caption = _unwrap_caption_text(result.get("reply"))
        caption = re.sub(
            r"^(?:mô tả|caption|description)\s*:\s*",
            "",
            caption,
            flags=re.IGNORECASE,
        ).strip()
        if len(caption) >= 2 and caption[0] == caption[-1] and caption[0] in {'"', "'"}:
            caption = caption[1:-1].strip()
        if not caption:
            raise AiAssistantError("AI chưa tạo được mô tả cho video này")
        return {
            "caption": caption[:10000],
            "provider": str(result.get("provider") or ""),
            "model": str(result.get("model") or ""),
        }
