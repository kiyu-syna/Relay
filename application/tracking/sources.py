import hashlib
from typing import Iterable
from urllib.parse import unquote, urlparse


DEFAULT_SOURCE_INTERVAL_MINUTES = 15
MAX_NEW_VIDEOS_PER_SOURCE = 1
SUPPORTED_SOURCE_PLATFORMS = ("douyin", "tiktok", "youtube", "facebook", "instagram")
# Platforms whose channels are read with yt-dlp and RSS rather than the TikTok/Douyin APIs.
SOCIAL_SOURCE_PLATFORMS = ("youtube", "facebook", "instagram")
SOURCE_PLATFORM_NAMES = {
    "douyin": "Douyin",
    "tiktok": "TikTok",
    "youtube": "YouTube",
    "facebook": "Facebook",
    "instagram": "Instagram",
}
# Instagram and Facebook paths that are pages of the site, never an account.
_INSTAGRAM_RESERVED = {"p", "reel", "reels", "tv", "explore", "stories", "accounts", "direct", "about"}
_FACEBOOK_RESERVED = {
    "watch", "reel", "reels", "groups", "events", "marketplace", "gaming", "share",
    "stories", "photo", "photo.php", "story.php", "permalink.php", "login", "home.php",
}


def source_needs_browser(platform: str) -> bool:
    """YouTube channels are read from their public feed; every other source is read in the browser."""
    return str(platform or "").strip().casefold() != "youtube"


def _interval(value, fallback: int = DEFAULT_SOURCE_INTERVAL_MINUTES) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError):
        result = fallback
    return result if result > 0 else fallback


def normalize_tiktok_unique_id(value) -> str:
    raw = unquote(str(value or "").strip())
    if not raw:
        return ""
    if "://" in raw:
        path = urlparse(raw).path
        raw = next((part for part in path.split("/") if part.startswith("@")), "")
    return raw.strip().lstrip("@").split("?")[0].split("/")[0].strip()


def _url_parts(value: str) -> tuple[str, list[str], str]:
    """Host, path segments and query of a link typed with or without https://."""
    raw = value if "://" in value else f"https://{value}"
    parsed = urlparse(raw)
    host = (parsed.hostname or "").casefold()
    return host, [part for part in parsed.path.split("/") if part], parsed.query


def normalize_youtube_channel(value) -> str:
    """``@handle``, ``UC…`` channel id, or ``c/name`` / ``user/name`` for old custom links."""
    raw = unquote(str(value or "").strip())
    if not raw:
        return ""
    if "youtube.com" in raw.casefold() or "youtu.be" in raw.casefold():
        _host, parts, _query = _url_parts(raw)
        if not parts:
            return ""
        first = parts[0]
        if first.startswith("@"):
            return first
        if first in {"channel", "c", "user"} and len(parts) > 1:
            return parts[1] if first == "channel" else f"{first}/{parts[1]}"
        return ""
    legacy = raw.split("?")[0].strip("/").split("/")
    if len(legacy) >= 2 and legacy[0] in {"c", "user"} and legacy[1]:
        return f"{legacy[0]}/{legacy[1]}"
    raw = raw.split("?")[0].split("/")[0].strip()
    if raw.startswith("UC") and len(raw) == 24:
        return raw
    handle = raw.lstrip("@")
    return f"@{handle}" if handle else ""


def youtube_channel_url(channel: str) -> str:
    if channel.startswith("@") or channel.startswith(("c/", "user/")):
        return f"https://www.youtube.com/{channel}"
    return f"https://www.youtube.com/channel/{channel}"


def normalize_instagram_username(value) -> str:
    raw = unquote(str(value or "").strip())
    if not raw:
        return ""
    if "instagram.com" in raw.casefold():
        _host, parts, _query = _url_parts(raw)
        raw = parts[0] if parts else ""
    username = raw.lstrip("@").split("?")[0].split("/")[0].strip()
    if username.casefold() in _INSTAGRAM_RESERVED:
        return ""
    return username


def normalize_facebook_page(value) -> str:
    """The page's slug (``MrBeast6000``) or numeric id of a ``profile.php?id=`` link."""
    raw = unquote(str(value or "").strip())
    if not raw:
        return ""
    if "facebook.com" in raw.casefold() or "fb.com" in raw.casefold():
        _host, parts, query = _url_parts(raw)
        if parts and parts[0] == "profile.php":
            return next(
                (item[3:] for item in query.split("&") if item.startswith("id=") and item[3:].isdigit()),
                "",
            )
        if parts and parts[0] == "people" and len(parts) > 2:
            return parts[2] if parts[2].isdigit() else ""
        raw = parts[0] if parts else ""
    slug = raw.lstrip("@").split("?")[0].split("/")[0].strip()
    if slug.casefold() in _FACEBOOK_RESERVED:
        return ""
    return slug


def facebook_page_url(page: str) -> str:
    if page.isdigit():
        return f"https://www.facebook.com/profile.php?id={page}"
    return f"https://www.facebook.com/{page}"


def _social_identity(platform: str, raw: dict) -> tuple[str, str]:
    """The account id and canonical channel link of a YouTube, Facebook or Instagram source."""
    candidates = (raw.get("unique_id"), raw.get("profile_url"))
    if platform == "youtube":
        channel = next((found for found in map(normalize_youtube_channel, candidates) if found), "")
        return channel, youtube_channel_url(channel) if channel else ""
    if platform == "instagram":
        username = next((found for found in map(normalize_instagram_username, candidates) if found), "")
        return username, f"https://www.instagram.com/{username}/" if username else ""
    page = next((found for found in map(normalize_facebook_page, candidates) if found), "")
    return page, facebook_page_url(page) if page else ""


def tracking_source_key(platform: str, identity: str) -> str:
    normalized_platform = str(platform or "").strip().casefold()
    raw_identity = str(identity or "").strip()
    if normalized_platform == "douyin":
        return hashlib.sha1(raw_identity.encode("utf-8")).hexdigest()[:12]
    normalized_identity = raw_identity.casefold()
    digest = hashlib.sha1(
        f"{normalized_platform}:{normalized_identity}".encode("utf-8")
    ).hexdigest()[:12]
    return f"{normalized_platform}_{digest}"


def _normalize_tracking_source(raw: dict, common_interval: int) -> dict | None:
    platform = str(raw.get("platform") or "").strip().casefold()
    if platform not in SUPPORTED_SOURCE_PLATFORMS:
        return None

    enabled = bool(raw.get("enabled", True))
    display_name = str(raw.get("display_name") or "").strip()
    # The scan interval is fixed; per-source and per-profile values are ignored.
    interval = DEFAULT_SOURCE_INTERVAL_MINUTES
    if platform == "douyin":
        sec_uid = str(raw.get("sec_uid") or "").strip()
        if not sec_uid:
            return None
        return {
            "platform": "douyin",
            "source_key": tracking_source_key("douyin", sec_uid),
            "display_name": display_name,
            "profile_url": str(raw.get("profile_url") or "").strip(),
            "target_sec_uid": sec_uid,
            "sec_uid": sec_uid,
            "unique_id": "",
            "enabled": enabled,
            "check_interval_minutes": interval,
        }

    if platform in SOCIAL_SOURCE_PLATFORMS:
        unique_id, profile_url = _social_identity(platform, raw)
        if not unique_id:
            return None
        extra = {"shorts_only": raw.get("shorts_only") is not False} if platform == "youtube" else {}
        return {
            **extra,
            "platform": platform,
            "source_key": tracking_source_key(platform, unique_id),
            "display_name": display_name,
            "profile_url": profile_url,
            "target_sec_uid": "",
            "sec_uid": "",
            "unique_id": unique_id,
            "enabled": enabled,
            "check_interval_minutes": interval,
        }

    unique_id = normalize_tiktok_unique_id(
        raw.get("unique_id") or raw.get("profile_url")
    )
    sec_uid = str(raw.get("sec_uid") or "").strip()
    if not unique_id:
        return None
    profile_url = str(raw.get("profile_url") or "").strip()
    if not profile_url:
        profile_url = f"https://www.tiktok.com/@{unique_id}"
    return {
        "platform": "tiktok",
        "source_key": tracking_source_key("tiktok", sec_uid or unique_id),
        "display_name": display_name,
        "profile_url": profile_url,
        "target_sec_uid": sec_uid,
        "sec_uid": sec_uid,
        "unique_id": unique_id,
        "enabled": enabled,
        "check_interval_minutes": interval,
    }


def source_identity(source: dict) -> str:
    """``platform:account`` of a source; account names are compared without case except Douyin's sec_uid."""
    platform = str(source.get("platform") or "")
    value = str(source.get("sec_uid") or source.get("unique_id") or "")
    return f"{platform}:{value if platform == 'douyin' else value.casefold()}"


def get_tracking_sources(
    profile_config: dict,
    include_disabled: bool = False,
) -> list[dict]:
    common_interval = _interval(profile_config.get("check_interval_minutes"))
    raw_sources = profile_config.get("tracking_sources")
    if not isinstance(raw_sources, list):
        return []

    normalized = []
    for raw in raw_sources:
        if not isinstance(raw, dict):
            continue
        source = _normalize_tracking_source(raw, common_interval)
        if source is not None:
            normalized.append(source)

    deduplicated = []
    seen = set()
    for source in normalized:
        identity = source_identity(source)
        if identity in seen:
            continue
        seen.add(identity)
        if include_disabled or source.get("enabled", True):
            deduplicated.append(source)
    return deduplicated


def serialize_tracking_sources(
    sources: Iterable[dict],
    common_interval: int = DEFAULT_SOURCE_INTERVAL_MINUTES,
) -> list[dict]:
    serialized = []
    for raw in sources:
        if not isinstance(raw, dict):
            continue
        source = _normalize_tracking_source(raw, common_interval)
        if source is None:
            continue
        row = {
            "platform": source["platform"],
            "display_name": source["display_name"],
            "profile_url": source["profile_url"],
            "enabled": source["enabled"],
            "check_interval_minutes": source["check_interval_minutes"],
        }
        if source["platform"] == "douyin":
            row["sec_uid"] = source["sec_uid"]
        else:
            row["unique_id"] = source["unique_id"]
            row["sec_uid"] = source["sec_uid"]
        if "shorts_only" in source:
            row["shorts_only"] = source["shorts_only"]
        serialized.append(row)
    return serialized


def tracking_source_label(
    source: dict,
    index: int | None = None,
    total: int | None = None,
) -> str:
    display_name = str(source.get("display_name") or "").strip()
    if index is not None:
        count_part = (
            f"nguồn {index}/{total}"
            if total is not None and total > 0
            else f"nguồn {index}"
        )
        return f"{count_part} ({display_name})" if display_name else count_part

    if display_name:
        return display_name
    platform = str(source.get("platform") or "")
    if platform == "tiktok":
        unique_id = str(source.get("unique_id") or "").strip()
        return f"@{unique_id}" if unique_id else "TikTok"
    if platform in SOCIAL_SOURCE_PLATFORMS:
        unique_id = str(source.get("unique_id") or "").strip()
        if not unique_id:
            return SOURCE_PLATFORM_NAMES[platform]
        if platform == "instagram":
            return f"@{unique_id}"
        return unique_id
    sec_uid = str(source.get("sec_uid") or source.get("target_sec_uid") or "")
    return f"...{sec_uid[-10:]}" if sec_uid else "Douyin"
