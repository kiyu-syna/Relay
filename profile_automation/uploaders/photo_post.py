"""Photo posts: one or several images shared as a single post (Facebook, Instagram and Threads only)."""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any

PHOTO_SUFFIXES = frozenset({".jpg", ".jpeg", ".png"})
PHOTO_PLATFORMS = ("facebook", "instagram", "threads")
MAX_PHOTOS = 10
# The pipeline hands the images of a photo post to the uploaders under this profile key.
IMAGES_KEY = "_runtime_images"


def is_photo(path: str | Path) -> bool:
    return Path(str(path)).suffix.lower() in PHOTO_SUFFIXES


def images_of(profile: dict) -> list[str]:
    return [str(item) for item in profile.get(IMAGES_KEY) or () if str(item or "").strip()]


def validate_photos(paths) -> list[Path]:
    """The images of one post, resolved, in the given order. Raises with a message for the person."""
    items = [str(item or "").strip() for item in paths or ()]
    items = [item for item in items if item]
    if not items:
        raise ValueError("Bài ảnh chưa có ảnh nào.")
    if len(items) > MAX_PHOTOS:
        raise ValueError(f"Một bài chỉ được tối đa {MAX_PHOTOS} ảnh.")
    resolved: list[Path] = []
    for item in items:
        path = Path(item).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise FileNotFoundError(f"Không tìm thấy ảnh: {item}")
        if not is_photo(path):
            raise ValueError(f"Chỉ nhận ảnh JPG hoặc PNG, không nhận {path.name}.")
        if path.stat().st_size <= 0:
            raise ValueError(f"Ảnh đang rỗng: {path.name}")
        resolved.append(path.resolve())
    return resolved


def _url_from_ids(created: dict) -> str:
    """``story_id`` is base64 of ``S:_I<author>:<post id>``; both ids must agree with ``post_id``."""
    post_id = str(created.get("post_id") or "")
    try:
        decoded = base64.b64decode(str(created.get("story_id") or ""), validate=True).decode("ascii")
    except (ValueError, UnicodeDecodeError):
        return ""
    match = re.fullmatch(r"S:_I(\d+):(\d+)(?::\d+)?", decoded)
    if not match or match[2] != post_id:
        return ""
    return f"https://www.facebook.com/{match[1]}/posts/{post_id}"


def facebook_story_url(body: str) -> str:
    """The new post's address from Facebook's ``ComposerStoryCreateMutation`` answer (one JSON object per line)."""
    for line in str(body or "").splitlines():
        line = line.removeprefix("for (;;);").strip()
        if not line:
            continue
        try:
            payload: Any = json.loads(line)
        except ValueError:
            continue
        data = payload.get("data") if isinstance(payload, dict) else None
        created = data.get("story_create") if isinstance(data, dict) else None
        story = created.get("story") if isinstance(created, dict) else None
        url = str(story.get("url") or "") if isinstance(story, dict) else ""
        if url.startswith("https://www.facebook.com/"):
            return url
        # Facebook may publish after answering: no story yet, only its ids.
        url = _url_from_ids(created) if isinstance(created, dict) else ""
        if url:
            return url
    return ""
