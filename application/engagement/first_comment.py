"""The first comment under a post Relay has just published (a shop link, a question, "follow for part 2").

A profile sets it once (``first_comment`` in its config); after each confirmed post on a chosen platform, one
comment task goes into the comment queue, due a few minutes later. The queue sends it like any other comment:
paced, one browser at a time, stopped and reported on a CAPTCHA or a sign-out.

TikTok is left out on purpose: it does not let links in comments, and a link is what this is mostly for.
"""
from __future__ import annotations

import random
import threading
from typing import Any, Callable

from core.utils import logger


FIRST_COMMENT_PLATFORMS = ("youtube", "facebook", "instagram", "x", "threads")
DEFAULT_DELAY_MINUTES = 2
MAX_DELAY_MINUTES = 120
MAX_TEXTS = 30
MAX_TEXT_LENGTH = 2000

_sink: Callable[..., Any] | None = None
_lock = threading.Lock()


def normalize_first_comment(value: Any) -> dict[str, Any]:
    """The stored shape of a profile's ``first_comment`` setting, from whatever the app sent."""
    raw = value if isinstance(value, dict) else {}
    texts: list[str] = []
    for text in raw.get("texts") or []:
        text = str(text or "").strip()[:MAX_TEXT_LENGTH]
        if text and text not in texts:
            texts.append(text)
    platforms = [
        platform for platform in FIRST_COMMENT_PLATFORMS if platform in {str(item) for item in raw.get("platforms") or []}
    ]
    try:
        delay = int(raw.get("delay_minutes", DEFAULT_DELAY_MINUTES))
    except (TypeError, ValueError):
        delay = DEFAULT_DELAY_MINUTES
    return {
        "enabled": bool(raw.get("enabled", False)),
        "texts": texts[:MAX_TEXTS],
        "platforms": platforms if "platforms" in raw else list(FIRST_COMMENT_PLATFORMS),
        "delay_minutes": max(0, min(MAX_DELAY_MINUTES, delay)),
    }


def first_comment_problem(settings: dict[str, Any]) -> str:
    """Why these settings cannot work (a text too long for a chosen platform), or ""."""
    from application.engagement.comment_text import MAX_LENGTH, PLATFORM_LABELS, comment_length

    # No text or no platform yet is not a problem: the page saves while the person is still filling it in.
    if not settings.get("enabled"):
        return ""
    for index, text in enumerate(settings["texts"], start=1):
        for platform in settings["platforms"]:
            length = comment_length(text, platform)
            if length > MAX_LENGTH[platform]:
                return (
                    f"Bình luận đầu tiên số {index} dài {length} ký tự, quá giới hạn {MAX_LENGTH[platform]} "
                    f"của {PLATFORM_LABELS[platform]}."
                )
    return ""


def set_first_comment_sink(sink: Callable[..., Any] | None) -> None:
    """Where first comments go: ``CommentService.queue_first_comment`` once the app is up; None turns it off."""
    global _sink
    with _lock:
        _sink = sink


def pick_text(texts: list[str], rng: random.Random | None = None) -> str:
    """One of the texts, at random: the same words under every post look like a bot."""
    return (rng or random).choice(texts) if texts else ""


def queue_first_comment(profile: dict, platform: str, post_url: str, *, video_id: str = "") -> dict | None:
    """After a confirmed post: queue the profile's first comment for it, if it has one for ``platform``.

    Never raises: the post went out, and a comment that cannot be queued must not turn it into a failure.
    """
    settings = normalize_first_comment((profile or {}).get("first_comment"))
    if not settings["enabled"] or platform not in settings["platforms"] or not settings["texts"]:
        return None
    profile_id = str(profile.get("id") or "")
    if not post_url:
        logger.warning(
            "[Bình luận đầu] %s của hồ sơ %s: không lấy được link bài vừa đăng (video %s), nên không bình luận.",
            platform,
            profile_id,
            video_id,
        )
        return None
    with _lock:
        sink = _sink
    if sink is None:
        return None
    try:
        task = sink(
            profile_id=profile_id,
            platform=platform,
            post_url=post_url,
            content=pick_text(settings["texts"]),
            delay_seconds=settings["delay_minutes"] * 60,
        )
        if task is None:
            logger.info("[Bình luận đầu] Bài này đã có bình luận đầu, không xếp thêm: %s", post_url)
            return None
        logger.info(
            "[Bình luận đầu] Đã xếp bình luận đầu cho %s của hồ sơ %s, gửi sau khoảng %s phút: %s",
            platform,
            profile_id,
            settings["delay_minutes"],
            post_url,
        )
        return task
    except Exception as exc:  # noqa: BLE001 - see the docstring
        logger.warning("[Bình luận đầu] Không xếp được bình luận đầu cho %s (%s): %s", platform, post_url, exc)
        return None
