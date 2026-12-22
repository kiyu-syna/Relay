"""Caption rules of the platforms that cap post text (X weighted length, Instagram length and hashtags)."""
from __future__ import annotations

import re

X_TWEET_LIMIT = 280
X_PREMIUM_LIMIT = 4000
X_URL_WEIGHT = 23  # every http(s) link counts as 23 after t.co shortening
IG_CAPTION_LIMIT = 2200
IG_MAX_HASHTAGS = 30
THREADS_TEXT_LIMIT = 500

_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_URL_TRAILING = ".,;:!?)】》'\""
_HASHTAG_RE = re.compile(r"#[^\s#@]+")
_TRAILING_ENTITY_RE = re.compile(r"(?:^|\s)[#@][^\s#@]+$")
_ELLIPSIS = "…"


def _char_weight(ch: str) -> int:
    """twitter-text v3: U+0000..U+10FF count 1 (so do U+2000..U+200D); everything else (CJK, emoji...) counts 2."""
    code = ord(ch)
    if code <= 0x10FF or 0x2000 <= code <= 0x200D:
        return 1
    return 2


def _url_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    for match in _URL_RE.finditer(text):
        trimmed = match.group(0).rstrip(_URL_TRAILING)
        if trimmed and trimmed not in {"http://", "https://"}:
            spans.append((match.start(), match.start() + len(trimmed)))
    return spans


def x_weighted_length(text: str) -> int:
    """Length of a post as X counts it."""
    text = str(text or "")
    total = 0
    cursor = 0
    for start, end in _url_spans(text):
        total += sum(_char_weight(ch) for ch in text[cursor:start]) + X_URL_WEIGHT
        cursor = end
    return total + sum(_char_weight(ch) for ch in text[cursor:])


def trim_to_x_limit(text: str, limit: int = X_TWEET_LIMIT) -> str:
    """Cut ``text`` to at most ``limit`` weight, ending with an ellipsis, never inside a link or an emoji."""
    text = re.sub(r"[ \t]+", " ", str(text or "")).strip()
    if x_weighted_length(text) <= limit:
        return text
    budget = limit - _char_weight(_ELLIPSIS)
    spans = {start: end for start, end in _url_spans(text)}
    used = 0
    index = 0
    while index < len(text):
        if index in spans:
            if used + X_URL_WEIGHT > budget:
                break
            used += X_URL_WEIGHT
            index = spans[index]
            continue
        weight = _char_weight(text[index])
        if used + weight > budget:
            break
        used += weight
        index += 1
    cut = text[:index].rstrip()
    # Prefer ending on a word: back up to the last space when that loses little.
    space = cut.rfind(" ")
    if space > 0 and len(cut) - space <= max(12, len(cut) // 4):
        cut = cut[:space].rstrip()
    return cut + _ELLIPSIS


def ends_with_open_entity(text: str) -> bool:
    """A post that ends in ``#tag`` / ``@name`` leaves X's suggestion list open over the Post button."""
    return bool(_TRAILING_ENTITY_RE.search(text or ""))


def build_x_text(caption: str, *, limit: int = X_TWEET_LIMIT) -> str:
    text = trim_to_x_limit(caption, limit)
    if ends_with_open_entity(text) and x_weighted_length(text) + 1 <= limit:
        text += " "  # the space closes the suggestion list
    return text


def build_instagram_caption(caption: str, *, limit: int = IG_CAPTION_LIMIT, max_hashtags: int = IG_MAX_HASHTAGS) -> str:
    """Caption within Instagram's length cap and its 30-hashtag cap (the extra hashtags are dropped)."""
    text = str(caption or "").strip()
    kept = 0

    def keep(match: re.Match) -> str:
        nonlocal kept
        kept += 1
        return match.group(0) if kept <= max_hashtags else ""

    text = _HASHTAG_RE.sub(keep, text)
    text = re.sub(r"[ \t]{2,}", " ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + _ELLIPSIS
    return text


def build_threads_text(caption: str, *, limit: int = THREADS_TEXT_LIMIT) -> str:
    """Post text within Threads' 500 characters, cut on a word with an ellipsis."""
    text = re.sub(r"[ \t]{2,}", " ", str(caption or "")).strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rstrip()
    space = max(cut.rfind(" "), cut.rfind("\n"))
    if space > 0 and len(cut) - space <= max(12, len(cut) // 4):
        cut = cut[:space].rstrip()
    return cut + _ELLIPSIS
