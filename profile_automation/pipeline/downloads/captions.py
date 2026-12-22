from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Optional

from core.runtime_paths import profile_state_dir
from core.utils import logger
from profile_automation.watchers.douyin_video import DouyinVideo

_ROTATION_LOCK = threading.RLock()


def _rotation_file_path() -> Path:
    target_dir = profile_state_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir / "caption_rotation.json"


def _load_rotation_state() -> dict[str, int]:
    path = _rotation_file_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): int(v) for k, v in data.items() if str(v).isdigit()}
    except Exception as exc:
        logger.warning("Không thể đọc file trạng thái xoay vòng caption: %s", exc)
    return {}


def _save_rotation_state(state: dict[str, int]) -> None:
    path = _rotation_file_path()
    tmp_path = path.with_suffix(".tmp")
    try:
        tmp_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        tmp_path.replace(path)
    except Exception as exc:
        logger.warning("Không thể lưu file trạng thái xoay vòng caption: %s", exc)
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


def get_profile_captions(profile: dict) -> list[str]:
    """Return the list of configured default captions for this profile."""
    raw_captions = profile.get("default_captions")
    if isinstance(raw_captions, list):
        cleaned = [str(c).strip() for c in raw_captions if str(c).strip()]
        if cleaned:
            return cleaned
    single = str(profile.get("default_caption") or "").strip()
    if single:
        return [single]
    return []


def get_next_rotated_caption(profile_id: str, captions: list[str]) -> str:
    """Select the next caption from the list in round-robin order and advance index."""
    if not captions:
        return ""
    if len(captions) == 1:
        return captions[0]

    key = str(profile_id or "default").strip()
    with _ROTATION_LOCK:
        state = _load_rotation_state()
        current_idx = state.get(key, 0) % len(captions)
        chosen = captions[current_idx]
        next_idx = (current_idx + 1) % len(captions)
        state[key] = next_idx
        _save_rotation_state(state)

    logger.info(
        "[Profile %s] Xoay vòng mô tả: Dùng caption #%d/%d (lần sau sẽ dùng #%d/%d).",
        key,
        current_idx + 1,
        len(captions),
        next_idx + 1,
        len(captions),
    )
    return chosen


def reset_caption_rotation(profile_id: str | None = None) -> None:
    """Reset rotation state (for tests or manual reset)."""
    with _ROTATION_LOCK:
        if profile_id is None:
            _save_rotation_state({})
        else:
            state = _load_rotation_state()
            state.pop(str(profile_id).strip(), None)
            _save_rotation_state(state)


def _download_path(default_folder: str, profile_id: str, video_id: str, save_dir: str | None) -> str:
    """The folder chosen for the profile wins; otherwise Videos/<default_folder>/Profile <id>."""
    chosen = str(save_dir or "").strip()
    folder = (
        os.path.expanduser(chosen)
        if chosen
        else os.path.join(os.path.expanduser("~"), "Videos", default_folder, f"Profile {profile_id}")
    )
    filename = f"[Profile {profile_id}]_{video_id}.mp4"
    return os.path.normpath(os.path.join(folder, filename))


def get_tracking_download_path(profile_id: str, video_id: str, save_dir: str | None = None) -> str:
    return _download_path("Tracking Douyin", profile_id, video_id, save_dir)


def get_tiktok_tracking_download_path(profile_id: str, video_id: str, save_dir: str | None = None) -> str:
    return _download_path("Tracking TikTok", profile_id, video_id, save_dir)


def get_social_tracking_download_path(
    platform: str, profile_id: str, video_id: str, save_dir: str | None = None
) -> str:
    """Where a tracked YouTube, Facebook or Instagram video is saved."""
    label = {"youtube": "YouTube", "facebook": "Facebook", "instagram": "Instagram"}.get(
        str(platform or "").casefold(), "Social"
    )
    return _download_path(f"Tracking {label}", profile_id, video_id, save_dir)


def use_auto_translate(profile: dict) -> bool:
    return bool((profile.get("caption_options") or {}).get("auto_translate", False))


def use_ai_generated_caption(profile: dict) -> bool:
    options = profile.get("caption_options") or {}
    return bool(options.get("ai_generate", False)) and bool(str(options.get("ai_generate_prompt") or "").strip())


GENERATE_SYSTEM_PROMPT = (
    "Bạn viết mô tả để đăng một video lên mạng xã hội. Hãy viết đúng MỘT mô tả hoàn chỉnh theo yêu cầu "
    "của người dùng. Chỉ trả về nội dung mô tả cuối cùng: không giải thích, không đặt trong dấu ngoặc kép, "
    "không thêm tiêu đề như 'Mô tả:'."
)


def generate_caption_from_prompt(prompt: str) -> str:
    """A caption written by the configured AI from the prompt alone (the source video's own text is not used)."""
    from services.translation.caption_translation_service import complete

    text = complete(str(prompt).strip(), GENERATE_SYSTEM_PROMPT)
    text = text.strip()
    for prefix in ("Mô tả:", "Caption:", "Description:"):
        if text.lower().startswith(prefix.lower()):
            text = text[len(prefix):].strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1].strip()
    return text[:10000]


def use_source_original_caption(profile: dict, source_platform: str) -> bool:
    # A translated or AI-written caption replaces the raw source text in the uploaders.
    if use_auto_translate(profile) or use_ai_generated_caption(profile):
        return False
    options = profile.get("caption_options") or {}
    platform = str(source_platform or "douyin").strip().casefold()
    if platform not in ("douyin", "tiktok"):
        # The profile page sets "keep the original caption" once for every source.
        return bool(options.get("tiktok_use_original_desc") or options.get("douyin_use_original_desc"))
    return bool(options.get(f"{platform}_use_original_desc", False))


def resolve_runtime_caption(
    profile: dict,
    profile_id: str,
    video: DouyinVideo,
    source_label: str = "",
    source_platform: str = "douyin",
) -> Optional[str]:
    original = str(getattr(video, "desc", "") or "")
    if use_ai_generated_caption(profile):
        try:
            generated = generate_caption_from_prompt(str((profile.get("caption_options") or {}).get("ai_generate_prompt")))
            if generated:
                logger.info("[Profile %s] Đã tạo mô tả AI cho video %s.", profile_id, video.aweme_id)
                return generated
        except Exception as exc:  # noqa: BLE001 - the video is still published, with the default caption
            logger.warning(
                "[Profile %s] Tạo mô tả AI cho video %s thất bại, dùng mô tả mặc định: %s",
                profile_id,
                video.aweme_id,
                exc,
            )
    elif use_auto_translate(profile) and original.strip():
        try:
            from services.translation.caption_translation_service import translate_caption

            translated = translate_caption(
                original,
                str((profile.get("caption_options") or {}).get("translate_prompt") or ""),
            )
            logger.info("[Profile %s] Đã dịch mô tả video %s bằng AI.", profile_id, video.aweme_id)
            return translated
        except Exception as exc:
            logger.warning(
                "[Profile %s] Dịch mô tả video %s thất bại, dùng mô tả gốc: %s",
                profile_id,
                video.aweme_id,
                exc,
            )
            return original
    if use_source_original_caption(profile, source_platform):
        return original
    captions_list = get_profile_captions(profile)
    if captions_list:
        caption = get_next_rotated_caption(profile_id, captions_list)
    else:
        caption = str(getattr(video, "desc", "") or "").strip()
    logger.info(
        "[Profile %s] Dùng mô tả mặc định cho video %s.",
        profile_id,
        video.aweme_id,
    )
    return caption

