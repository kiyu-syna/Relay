"""Text of a comment: templates, cleaning, per-platform length, keyword filters.

Nothing here talks to a platform. Every comment Relay sends goes through ``finalize_comment``, whether a template,
the AI or a person wrote it, so the same limits hold for all of them.
"""
from __future__ import annotations

import random
import re
import unicodedata
from typing import Iterable

PLATFORMS = ("tiktok", "youtube", "facebook", "instagram", "x", "threads")
PLATFORM_LABELS = {"tiktok": "TikTok", "youtube": "YouTube", "facebook": "Facebook", "instagram": "Instagram", "x": "X", "threads": "Threads"}

# What a comment may be at most. The platforms allow more on some of them (YouTube 10 000, Facebook 8 000), but a
# long comment from an automated account reads as spam, so Relay keeps them short.
MAX_LENGTH = {"tiktok": 150, "youtube": 500, "facebook": 500, "instagram": 300, "x": 280, "threads": 500}
MIN_LENGTH = 2

MATCH_MODES = ("all", "any", "all_terms", "regex")
MAX_KEYWORDS = 30
MAX_KEYWORD_LENGTH = 200
MAX_TEMPLATES = 50
MAX_TEMPLATE_LENGTH = 600

_SPINTAX = re.compile(r"\{([^{}|]*(?:\|[^{}|]*)+)\}")
_LONG_DASH = re.compile(r"\s*—\s*|\s+–\s+")
_SEMICOLON = re.compile(r"(?<=\w);(?=\s)")  # not the one in ";)"
_LAST_STOP = re.compile(r"(?<![.。])[.。](?![.。])(?=[\W_]*$)")
_CURLY_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})
_PLACEHOLDER = re.compile(r"\{(nick|author|kw|post)\}")
_THINK = re.compile(r"<think>.*?(?:</think>|$)", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"^```[A-Za-z0-9_-]*\s*|\s*```$")
_LABEL = re.compile(
    r"^(?:bình luận|trả lời|phản hồi|nội dung|comment|reply|answer|output|评论|回复)\s*[:：]\s*", re.IGNORECASE
)
_URL = re.compile(r"(?:https?://|www\.)\S+|\b[a-z0-9-]+\.(?:com|net|org|vn|io|me|ly|co|xyz|link|shop)(?:/\S*)?\b", re.IGNORECASE)
_SPACES = re.compile(r"[ \t\u00a0\u3000]+")
_BLANK_LINES = re.compile(r"\n{3,}")
_QUOTES = {'"': '"', "'": "'", "“": "”", "‘": "’", "«": "»", "「": "」"}


class CommentTextError(ValueError):
    """The text cannot be sent as it is; the message says why, in Vietnamese."""


def expand_spintax(text: str, rng: random.Random | None = None) -> str:
    """``{a|b|c}`` becomes one of a, b, c. Groups do not nest; an empty choice is allowed (``{|!}``)."""
    chooser = rng or random.SystemRandom()
    return _SPINTAX.sub(lambda match: chooser.choice(match.group(1).split("|")), str(text or ""))


def render_template(template: str, context: dict, rng: random.Random | None = None) -> str:
    """Fill one template: spintax first, then ``{nick}``, ``{author}``, ``{kw}``, ``{post}``.

    A placeholder whose value is unknown is dropped, never sent as literal braces.
    """
    text = expand_spintax(template, rng)

    def value(match: re.Match) -> str:
        raw = str(context.get(match.group(1)) or "").strip().lstrip("@")
        return clean_inline(raw)[:60]

    filled = _PLACEHOLDER.sub(value, text)
    # An empty value leaves a double space or a space before punctuation ("Cảm ơn  nha", "chào , bạn").
    filled = re.sub(r" +([,.!?…])", r"\1", _SPACES.sub(" ", filled))
    return filled.strip()


def pick_template(templates: Iterable[str], context: dict, rng: random.Random | None = None, avoid: Iterable[str] = ()) -> str:
    """A rendered template, preferring one that differs from the recent ``avoid`` texts."""
    chooser = rng or random.SystemRandom()
    pool = [t for t in templates if str(t or "").strip()]
    if not pool:
        return ""
    recent = {normalize_for_compare(text) for text in avoid}
    rendered = ""
    for _ in range(6):
        rendered = render_template(chooser.choice(pool), context, chooser)
        if normalize_for_compare(rendered) not in recent:
            return rendered
    return rendered


def clean_inline(text: str) -> str:
    """Control and zero-width characters out, spaces collapsed, on one line."""
    return _SPACES.sub(" ", _strip_controls(str(text or "")).replace("\n", " ")).strip()


def _strip_controls(text: str) -> str:
    out = []
    for char in text:
        if char == "\n":
            out.append(char)
            continue
        category = unicodedata.category(char)
        # Cc control, Cf format (zero-width, bidi overrides: they can hide or reorder text), Co private use.
        if category in {"Cc", "Cf", "Co", "Cs"} and char not in {"\u200d"}:  # keep ZWJ: it joins emoji
            continue
        out.append(char)
    return "".join(out)


def clean_comment(text: str) -> str:
    """Remove what a model or a paste adds around the comment itself."""
    value = _THINK.sub("", str(text or "")).strip()
    value = _FENCE.sub("", value).strip()
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = _strip_controls(value)
    for _ in range(3):
        stripped = _LABEL.sub("", value).strip()
        if len(stripped) >= 2 and stripped[0] in _QUOTES and stripped[-1] == _QUOTES[stripped[0]]:
            stripped = stripped[1:-1].strip()
        if stripped == value:
            break
        value = stripped
    lines = [_SPACES.sub(" ", line).strip() for line in value.split("\n")]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


def typed_by_hand(text: str) -> str:
    """AI text with the punctuation nobody types in a comment taken out: the full stop at the very end (also before a
    closing emoji), long dashes, semicolons and curly quotes. "..." stays, and so do stops between two sentences."""
    value = _LONG_DASH.sub(", ", str(text or "").strip()).strip(" ,").replace("–", "-")
    value = _SEMICOLON.sub(",", value).translate(_CURLY_QUOTES)
    return _LAST_STOP.sub("", value).strip()


def x_weighted_length(text: str) -> int:
    """Length as X counts it: most Latin text 1 per character, everything else (CJK, emoji, Vietnamese letters
    with tone marks above U+10FF) 2, and any link 23."""
    total = 0
    rest = _URL.sub(lambda match: "\x00", str(text or ""))
    for char in rest:
        if char == "\x00":
            total += 23
            continue
        code = ord(char)
        if code <= 4351 or 8192 <= code <= 8205 or 8208 <= code <= 8223 or 8242 <= code <= 8247:
            total += 1
        else:
            total += 2
    return total


def comment_length(text: str, platform: str) -> int:
    if platform == "x":
        return x_weighted_length(text)
    return len(str(text or ""))


def trim_to_limit(text: str, platform: str, limit: int | None = None) -> str:
    """Cut at a word boundary so the text fits ``limit`` (default: the platform's)."""
    maximum = min(limit or MAX_LENGTH.get(platform, 300), MAX_LENGTH.get(platform, 300))
    value = str(text or "").strip()
    if comment_length(value, platform) <= maximum:
        return value
    cut = value
    while cut and comment_length(cut, platform) > maximum:
        cut = cut[:-1]
    space = cut.rfind(" ")
    if space >= len(cut) * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,.;:-–—")


def has_link(text: str) -> bool:
    return bool(_URL.search(str(text or "")))


def strip_links(text: str) -> str:
    return _SPACES.sub(" ", _URL.sub("", str(text or ""))).strip()


def finalize_comment(text: str, platform: str, *, max_chars: int = 0, allow_links: bool = False, trim: bool = True) -> str:
    """The exact text to send, or ``CommentTextError``.

    ``trim`` cuts what is too long (for template and AI output); a person's own text is refused instead, so it is
    never sent shorter than they wrote it.
    """
    if platform not in PLATFORMS:
        raise CommentTextError(f"Nền tảng không được hỗ trợ: {platform}")
    value = clean_comment(text)
    if not allow_links and has_link(value):
        raise CommentTextError("Bình luận có đường link; quy tắc này không cho phép gửi link.")
    limit = min(int(max_chars or 0) or MAX_LENGTH[platform], MAX_LENGTH[platform])
    if comment_length(value, platform) > limit:
        if not trim:
            raise CommentTextError(
                f"Bình luận dài {comment_length(value, platform)} ký tự, quá giới hạn {limit} của "
                f"{PLATFORM_LABELS[platform]}."
            )
        value = trim_to_limit(value, platform, limit)
    if len(value.strip()) < MIN_LENGTH:
        raise CommentTextError("Bình luận trống hoặc quá ngắn.")
    return value


def normalize_for_compare(text: str) -> str:
    """Case, accents and punctuation removed: two comments that read the same compare equal."""
    value = unicodedata.normalize("NFKD", str(text or "").casefold())
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[\W_]+", "", value)


def parse_keywords(values: Iterable[str] | str) -> list[str]:
    if isinstance(values, str):
        values = re.split(r"[\n,，;；]+", values)
    cleaned: list[str] = []
    for value in values or ():
        item = clean_inline(value)[:MAX_KEYWORD_LENGTH]
        if item and item not in cleaned:
            cleaned.append(item)
    return cleaned[:MAX_KEYWORDS]


def validate_keywords(mode: str, include: list[str]) -> None:
    if mode not in MATCH_MODES:
        raise CommentTextError(f"Cách lọc từ khóa không hợp lệ: {mode}")
    if mode == "regex":
        for pattern in include:
            try:
                re.compile(pattern, re.IGNORECASE)
            except re.error as exc:
                raise CommentTextError(f"Biểu thức chính quy không hợp lệ ({pattern}): {exc}") from exc


def keywords_match(text: str, mode: str, include: list[str], exclude: list[str]) -> tuple[bool, str]:
    """Whether ``text`` passes the rule's filter; the second value names the reason when it does not."""
    raw = str(text or "")[:2000]  # bounded input keeps a user regex fast
    folded = raw.casefold()
    for word in exclude:
        if word.casefold() in folded:
            return False, "excluded"
    if mode == "all" or not include:
        return True, ""
    if mode == "all_terms":
        matched = all(word.casefold() in folded for word in include)
    elif mode == "regex":
        matched = False
        for pattern in include:
            try:
                if re.search(pattern, raw, re.IGNORECASE):
                    matched = True
                    break
            except re.error:
                continue
    else:
        matched = any(word.casefold() in folded for word in include)
    return (True, "") if matched else (False, "filter")
