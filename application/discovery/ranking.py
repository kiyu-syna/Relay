"""Parse Douyin web responses into video candidates, filter and score them."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator

from profile_automation.watchers.douyin_video import _parse_aweme, extract_douyin_download_urls


@dataclass
class Candidate:
    aweme_id: str
    desc: str
    author: str
    followers: int
    likes: int
    comments: int
    shares: int
    collects: int
    create_time: int
    duration_s: float
    width: int
    height: int
    is_ad: bool
    download_url: str
    keywords: list[str] = field(default_factory=list)
    score: float = 0.0
    sec_uid: str = ""
    cover_url: str = ""
    download_urls: list[str] = field(default_factory=list)

    @property
    def url(self) -> str:
        return f"https://www.douyin.com/video/{self.aweme_id}"


@dataclass
class Filters:
    min_duration_s: float = 7
    max_duration_s: float = 180
    min_age_hours: float = 2
    max_age_days: float = 7
    min_likes: int = 1000
    blocked_words: tuple[str, ...] = ()


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def decode_payloads(body: str) -> list[dict]:
    """Return every JSON object in a body.

    A search response is either one JSON document or a streamed one: several documents
    separated by chunk-size lines.
    """
    text = (body or "").strip()
    if not text:
        return []
    decoder = json.JSONDecoder()
    payloads: list[dict] = []
    position = text.find("{")
    while position != -1:
        try:
            value, end = decoder.raw_decode(text, position)
        except ValueError:
            position = text.find("{", position + 1)
            continue
        if isinstance(value, dict):
            payloads.append(value)
        position = text.find("{", end)
    return payloads


def block_reason(payload: dict) -> str:
    """Why Douyin refused to answer a search, or an empty string."""
    nil_info = payload.get("search_nil_info")
    if isinstance(nil_info, dict) and "verify" in str(nil_info.get("search_nil_type", "")):
        return "verify_check (Douyin yêu cầu xác minh captcha)"
    status = _int(payload.get("status_code"))
    if status:
        return f"status_code={status} {payload.get('status_msg') or ''}".strip()
    return ""


def iter_awemes(node: Any) -> Iterator[dict]:
    """Yield video objects wherever a search layout puts them."""
    if isinstance(node, dict):
        if node.get("aweme_id") and isinstance(node.get("statistics"), dict):
            yield node
            return
        for value in node.values():
            yield from iter_awemes(value)
    elif isinstance(node, list):
        for value in node:
            yield from iter_awemes(value)


def _first_https(urls: Any) -> str:
    return next((str(url) for url in urls or [] if str(url).startswith("https://")), "")


def to_candidate(aweme: dict) -> Candidate | None:
    # Reuse the monitor's rules: photo posts, pinned, deleted and private videos are rejected.
    video = _parse_aweme(aweme)
    if video is None or not video.is_valid_video():
        return None
    stats = aweme.get("statistics") or {}
    author = aweme.get("author") or {}
    media = aweme.get("video") or {}
    return Candidate(
        aweme_id=video.aweme_id,
        desc=" ".join(str(video.desc or "").split()),
        author=str(video.author_nickname or ""),
        followers=_int(author.get("follower_count")),
        likes=_int(stats.get("digg_count")),
        comments=_int(stats.get("comment_count")),
        shares=_int(stats.get("share_count")),
        collects=_int(stats.get("collect_count")),
        create_time=_int(video.create_time),
        duration_s=video.duration_seconds,
        width=_int(media.get("width")),
        height=_int(media.get("height")),
        is_ad=bool(aweme.get("is_ads")),
        download_url=video.download_url,
        sec_uid=str(author.get("sec_uid") or ""),
        cover_url=_first_https((media.get("cover") or {}).get("url_list")),
        download_urls=extract_douyin_download_urls(aweme)[:6],
    )


def engagement(candidate: Candidate) -> int:
    """Likes, saves, shares and comments, with the stronger signals counting for more."""
    return candidate.likes + 2 * candidate.collects + 3 * candidate.shares + candidate.comments


def hourly_rate(candidate: Candidate, now: float) -> float:
    """Average engagement per hour since the video was posted."""
    return engagement(candidate) / max((now - candidate.create_time) / 3600, 1)


def score(candidate: Candidate, now: float) -> float:
    """Weighted engagement per unit of age, favouring videos that outgrow their channel."""
    age_hours = max((now - candidate.create_time) / 3600, 2)
    # An unknown follower count counts as a mid-sized channel: no bonus and no penalty.
    followers = candidate.followers or 100_000
    return engagement(candidate) / age_hours**0.8 / math.log10(followers + 100)


def reject_reason(candidate: Candidate, filters: Filters, now: float) -> str:
    age_hours = (now - candidate.create_time) / 3600
    if candidate.is_ad:
        return "ad"
    if not filters.min_duration_s <= candidate.duration_s <= filters.max_duration_s:
        return "duration"
    if age_hours < filters.min_age_hours:
        return "too_new"
    if age_hours > filters.max_age_days * 24:
        return "too_old"
    if candidate.likes < filters.min_likes:
        return "few_likes"
    if any(word and word in candidate.desc for word in filters.blocked_words):
        return "blocked_word"
    return ""


def _desc_key(desc: str) -> str:
    """Caption without hashtags and punctuation, to spot re-uploads. Empty when too short."""
    plain = re.sub(r"#\S+", "", desc)
    plain = re.sub(r"\W+", "", plain)
    return plain.casefold() if len(plain) >= 8 else ""


def rank(
    found: Iterable[tuple[str, Candidate]],
    filters: Filters,
    *,
    now: float,
    used_ids: set[str] | None = None,
) -> tuple[list[Candidate], dict[str, int]]:
    merged: dict[str, Candidate] = {}
    for keyword, candidate in found:
        kept = merged.setdefault(candidate.aweme_id, candidate)
        if keyword not in kept.keywords:
            kept.keywords.append(keyword)

    rejected: dict[str, int] = {}
    survivors: list[Candidate] = []
    for candidate in merged.values():
        reason = (
            "already_used"
            if candidate.aweme_id in (used_ids or set())
            else reject_reason(candidate, filters, now)
        )
        if reason:
            rejected[reason] = rejected.get(reason, 0) + 1
            continue
        candidate.score = score(candidate, now)
        survivors.append(candidate)

    ranked: list[Candidate] = []
    seen_descs: set[str] = set()
    for candidate in sorted(survivors, key=lambda item: item.score, reverse=True):
        key = _desc_key(candidate.desc)
        if key and key in seen_descs:
            rejected["duplicate_caption"] = rejected.get("duplicate_caption", 0) + 1
            continue
        seen_descs.add(key)
        ranked.append(candidate)
    return ranked, rejected


def load_used_ids(state_directory: Path) -> set[str]:
    """Video IDs Relay already tracked or published (any 15+ digit ID in its state files)."""
    used: set[str] = set()
    paths = [*state_directory.glob("*_seen.json"), state_directory / "video_jobs.json"]
    for path in paths:
        try:
            used.update(re.findall(r"(?<!\d)\d{18,20}(?!\d)", path.read_text(encoding="utf-8")))
        except OSError:
            continue
    return used
