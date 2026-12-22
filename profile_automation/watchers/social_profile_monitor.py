"""Watch a YouTube channel, Facebook page or Instagram account for new videos.

* YouTube needs no browser: the channel's public RSS feed lists its 15 newest uploads with their
  publish times. When the feed is down, yt-dlp reads the Shorts and Videos tabs instead.
* Facebook and Instagram are read in the Profile's own browser, the way a person scrolls the
  account's Reels tab; links are taken in the order the page shows them, pinned reels skipped.

New videos then get their real details (publish time, length, caption) from yt-dlp, which is also
what downloads them. Pages and feeds are only read: nothing is clicked or sent.
"""
from __future__ import annotations

import re
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, List, Optional

from application.tracking.sources import (
    SOURCE_PLATFORM_NAMES,
    facebook_page_url,
    tracking_source_key,
    youtube_channel_url,
)
from core.utils import logger
from profile_automation.watchers.profile_state import ProfileState
from services.browser.browser_profile_service import (
    configure_lightweight_scan_page,
    connected_browser_profile,
    create_background_page,
    is_browser_connection_error,
)


# Videos read per scan; only the newest unseen one is processed, the rest guard against deletions.
MAX_ITEMS_PER_SCAN = 6
# New videos looked up with yt-dlp per scan (each lookup takes a few seconds).
MAX_DETAIL_LOOKUPS = 2
# A "new" video published this long before the newest one already seen is an old one resurfacing
# (pinned, or shown again after a newer video was deleted), not a new upload.
RESURFACED_MARGIN_SECONDS = 3 * 86400
PAGE_TIMEOUT_MS = 30_000
LINKS_TIMEOUT_MS = 15_000
HTTP_TIMEOUT_SECONDS = 20
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_ATOM = "{http://www.w3.org/2005/Atom}"
_YT = "{http://www.youtube.com/xml/schemas/2015}"
_MEDIA = "{http://search.yahoo.com/mrss/}"
_CHANNEL_ID = re.compile(r'(?:"externalId"|"channelId"|<meta itemprop="identifier" content=)\s*:?\s*"(UC[\w-]{22})"')
_CANONICAL_CHANNEL = re.compile(r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"')

# Reel tiles of an account page, with whether each one is pinned. Only tiles that are laid out count:
# Facebook and Instagram also keep hidden links to reels elsewhere in the page.
_TILES_SCRIPT = r"""
(platform) => {
  const pattern = platform === "instagram" ? /\/reel\/([\w-]+)/ : /\/(?:reel|videos)\/(\d+)/;
  const pinned = (node) => [...node.querySelectorAll("svg[aria-label]")].some((svg) =>
    /pin|ghim|置顶|固定/i.test(svg.getAttribute("aria-label") || ""));
  const rows = [];
  for (const link of document.querySelectorAll('a[href*="/reel/"], a[href*="/videos/"]')) {
    const match = (link.getAttribute("href") || "").match(pattern);
    if (!match) continue;
    const box = link.getBoundingClientRect();
    if (box.width < 40 || box.height < 40) continue;
    rows.push({ id: match[1], pinned: pinned(link) });
  }
  return rows;
}
"""


@dataclass
class SocialVideo:
    """A video of a YouTube channel, Facebook page or Instagram account, shaped like TikTokVideo."""

    aweme_id: str
    share_url: str
    desc: str
    create_time: int
    duration_ms: int
    like_count: int
    play_count: int
    author_uid: str
    author_nickname: str
    download_url: str = ""
    download_urls: list[str] = field(default_factory=list)
    platform: str = ""
    # True once yt-dlp has filled in the real publish time, length and caption.
    detailed: bool = False

    @property
    def item_id(self) -> str:
        return self.aweme_id

    @property
    def duration_seconds(self) -> float:
        return self.duration_ms / 1000.0

    @property
    def created_at(self) -> datetime:
        return datetime.fromtimestamp(self.create_time)

    def is_valid_video(self) -> bool:
        return True


class SourceUnavailable(RuntimeError):
    """The account could not be read; the message says why, for the source's health row."""


def video_url(platform: str, video_id: str, *, shorts: bool = False) -> str:
    if platform == "youtube":
        return f"https://www.youtube.com/{'shorts/' if shorts else 'watch?v='}{video_id}"
    if platform == "instagram":
        return f"https://www.instagram.com/reel/{video_id}/"
    return f"https://www.facebook.com/reel/{video_id}"


def reels_url(platform: str, account: str) -> str:
    if platform == "instagram":
        return f"https://www.instagram.com/{account}/reels/"
    if account.isdigit():
        return f"{facebook_page_url(account)}&sk=reels_tab"
    return f"https://www.facebook.com/{account}/reels/"


def _http_get(url: str) -> str:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.8"},
    )
    with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:  # noqa: S310 - fixed https hosts
        return response.read().decode("utf-8", errors="replace")


def _timestamp(value: str) -> int:
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return 0


def parse_youtube_feed(xml_text: str) -> List[SocialVideo]:
    """Uploads of a channel's RSS feed, newest first."""
    root = ET.fromstring(xml_text)
    author = root.findtext(f"{_ATOM}author/{_ATOM}name") or ""
    channel_id = root.findtext(f"{_YT}channelId") or ""
    videos = []
    for entry in root.findall(f"{_ATOM}entry"):
        video_id = (entry.findtext(f"{_YT}videoId") or "").strip()
        if not video_id:
            continue
        link = entry.find(f"{_ATOM}link")
        href = str(link.get("href") if link is not None else "") or video_url("youtube", video_id)
        title = (entry.findtext(f"{_ATOM}title") or "").strip()
        group = entry.find(f"{_MEDIA}group")
        stats = group.find(f"{_MEDIA}community/{_MEDIA}statistics") if group is not None else None
        views = int(stats.get("views") or 0) if stats is not None and str(stats.get("views") or "").isdigit() else 0
        videos.append(
            SocialVideo(
                aweme_id=video_id,
                share_url=href,
                # The title is the Short's caption; descriptions are mostly links and promotions.
                desc=title,
                create_time=_timestamp(entry.findtext(f"{_ATOM}published") or ""),
                duration_ms=0,
                like_count=0,
                play_count=views,
                author_uid=channel_id,
                author_nickname=author,
                platform="youtube",
            )
        )
    videos.sort(key=lambda video: video.create_time, reverse=True)
    return videos


def is_youtube_short(video: SocialVideo) -> bool:
    return "/shorts/" in video.share_url


def _yt_dlp_flat(url: str, limit: int) -> dict[str, Any]:
    """A YouTube channel tab listed by yt-dlp without opening each video."""
    import yt_dlp

    from services.media_ingest.video_download import extractor_patterns

    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": "in_playlist",
        "playlistend": limit,
        "socket_timeout": HTTP_TIMEOUT_SECONDS,
        "allowed_extractors": extractor_patterns(["YoutubeTab"]),
        "logger": _QuietLogger(),
    }
    with yt_dlp.YoutubeDL(options) as reader:
        info = reader.extract_info(url, download=False)
    return info if isinstance(info, dict) else {}


class _QuietLogger:
    def debug(self, _message): pass
    def info(self, _message): pass
    def warning(self, _message): pass
    def error(self, _message): pass


def video_details(url: str, cancel: threading.Event | None = None) -> dict[str, Any]:
    """Publish time, length, caption and live state of one video, read with yt-dlp."""
    from services.media_ingest.video_download import read_video_details

    return read_video_details(url, cancel=cancel)


class SocialProfileMonitor:
    """Same interface as TikTokProfileMonitor, for YouTube, Facebook and Instagram sources."""

    def __init__(
        self,
        profile_id: str,
        platform: str,
        unique_id: str,
        gemlogin_profile_id: str,
        api_url: str = "http://127.0.0.1:1010",
        max_duration_sec: float = 0,
        state_dir: Optional[str] = None,
        source_key: Optional[str] = None,
        profile_config: Optional[dict] = None,
        shorts_only: bool = True,
    ):
        self.profile_id = str(profile_id)
        self.platform = str(platform or "").strip().casefold()
        if self.platform not in ("youtube", "facebook", "instagram"):
            raise ValueError(f"Nền tảng nguồn không hỗ trợ: {platform}")
        self.unique_id = str(unique_id or "").strip()
        self.gemlogin_profile_id = str(gemlogin_profile_id)
        self.api_url = api_url
        self.max_duration_sec = float(max_duration_sec or 0)
        self.profile_config = profile_config or {}
        self.shorts_only = bool(shorts_only)
        self.state = ProfileState(
            self.profile_id,
            source_key or tracking_source_key(self.platform, self.unique_id),
            state_dir,
        )
        self.last_scan_succeeded = False
        self.name = SOURCE_PLATFORM_NAMES[self.platform]

    # ------------------------------------------------------------------ YouTube
    def _youtube_channel_id(self) -> str:
        if self.unique_id.startswith("UC") and len(self.unique_id) == 24:
            return self.unique_id
        cached = str(self.state.recall("channel_id") or "")
        if cached:
            return cached
        channel_id = ""
        try:
            page = _http_get(youtube_channel_url(self.unique_id))
            found = _CANONICAL_CHANNEL.search(page) or _CHANNEL_ID.search(page)
            channel_id = found.group(1) if found else ""
        except Exception as exc:  # noqa: BLE001 - yt-dlp below is the second way
            logger.info("[Profile %s] Không đọc được trang kênh YouTube %s: %s", self.profile_id, self.unique_id, exc)
        if not channel_id:
            try:
                channel_id = str(_yt_dlp_flat(youtube_channel_url(self.unique_id), 1).get("channel_id") or "")
            except Exception as exc:  # noqa: BLE001
                logger.info("[Profile %s] yt-dlp không đọc được kênh %s: %s", self.profile_id, self.unique_id, exc)
        if not channel_id:
            raise SourceUnavailable(f"Không tìm thấy kênh YouTube {self.unique_id}. Kiểm tra lại link kênh.")
        self.state.remember("channel_id", channel_id)
        return channel_id

    def _youtube_from_tabs(self) -> List[SocialVideo]:
        """The Shorts tab (and Videos tab when long videos are wanted), newest first, no publish times."""
        tabs = ["shorts"] if self.shorts_only else ["shorts", "videos"]
        videos: List[SocialVideo] = []
        read_any = False
        for tab in tabs:
            try:
                info = _yt_dlp_flat(f"{youtube_channel_url(self.unique_id)}/{tab}", MAX_ITEMS_PER_SCAN)
            except Exception as exc:  # noqa: BLE001 - a channel without this tab
                logger.info("[Profile %s] Kênh %s không đọc được tab %s: %s", self.profile_id, self.unique_id, tab, exc)
                continue
            read_any = True
            for entry in info.get("entries") or []:
                video_id = str((entry or {}).get("id") or "")
                if not video_id:
                    continue
                videos.append(
                    SocialVideo(
                        aweme_id=video_id,
                        share_url=video_url("youtube", video_id, shorts=tab == "shorts"),
                        desc=str(entry.get("title") or ""),
                        create_time=0,
                        duration_ms=int(float(entry.get("duration") or 0) * 1000),
                        like_count=0,
                        play_count=int(entry.get("view_count") or 0),
                        author_uid=str(info.get("channel_id") or ""),
                        author_nickname=str(info.get("channel") or info.get("uploader") or ""),
                        platform="youtube",
                    )
                )
        if not read_any:
            raise SourceUnavailable(f"Không đọc được kênh YouTube {self.unique_id}.")
        return videos

    def _fetch_youtube(self) -> List[SocialVideo]:
        channel_id = self._youtube_channel_id()
        try:
            videos = parse_youtube_feed(
                _http_get(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}")
            )
        except Exception as exc:  # noqa: BLE001 - the feed is sometimes down; the tabs still work
            logger.info("[Profile %s] RSS kênh %s lỗi, đọc tab thay thế: %s", self.profile_id, self.unique_id, exc)
            return self._youtube_from_tabs()
        if self.shorts_only:
            videos = [video for video in videos if is_youtube_short(video)]
        return videos

    # --------------------------------------------------------- Facebook, Instagram
    def _scan_reels_page(self, page) -> List[SocialVideo]:
        url = reels_url(self.platform, self.unique_id)
        logger.info("[Profile %s] Đang mở %s: %s", self.profile_id, self.name, url)
        page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
        try:
            page.wait_for_selector('a[href*="/reel/"]', timeout=LINKS_TIMEOUT_MS)
        except Exception as exc:  # noqa: BLE001 - explained below from the page's address
            if is_browser_connection_error(exc, self.profile_config):
                raise
        current = str(page.url or "").casefold()
        if "checkpoint" in current or "challenge" in current:
            raise SourceUnavailable(
                f"{self.name} đang yêu cầu xác minh tài khoản trên trình duyệt của hồ sơ. "
                "Mở trình duyệt của hồ sơ, làm bước xác minh rồi chạy lại."
            )
        if "login" in current:
            raise SourceUnavailable(
                f"{self.name} chưa đăng nhập hoặc đã hết phiên trên trình duyệt của hồ sơ. "
                "Mở trình duyệt của hồ sơ, đăng nhập rồi chạy lại."
            )
        rows = page.evaluate(_TILES_SCRIPT, self.platform) or []
        videos: List[SocialVideo] = []
        seen: set[str] = set()
        for row in rows:
            video_id = str((row or {}).get("id") or "")
            if not video_id or video_id in seen:
                continue
            seen.add(video_id)
            if row.get("pinned"):
                continue
            videos.append(
                SocialVideo(
                    aweme_id=video_id,
                    share_url=video_url(self.platform, video_id),
                    desc="",
                    create_time=0,
                    duration_ms=0,
                    like_count=0,
                    play_count=0,
                    author_uid=self.unique_id,
                    author_nickname=self.unique_id,
                    platform=self.platform,
                )
            )
        if not videos:
            raise SourceUnavailable(
                f"Không thấy video nào trên trang {self.name} {self.unique_id} "
                "(trang không tồn tại, riêng tư, chưa có reel hoặc chưa tải xong)."
            )
        return videos

    def _fetch_reels(self, page=None) -> List[SocialVideo]:
        if page is not None:
            return self._scan_reels_page(page)
        with connected_browser_profile(
            self.gemlogin_profile_id,
            self.api_url,
            profile_config=self.profile_config,
            resource_saving=True,
            close_profile_on_exit=True,
        ) as browser, ExitStack() as cleanup:
            if not browser.contexts:
                raise SourceUnavailable(f"Trình duyệt không có phiên để quét {self.name}.")
            created = create_background_page(browser, browser.contexts[0])
            cleanup.callback(_close_quietly, created)
            configure_lightweight_scan_page(created)
            return self._scan_reels_page(created)

    # -------------------------------------------------------------------- shared
    def _add_details(self, video: SocialVideo) -> Optional[SocialVideo]:
        """Fill in the real details; None when the video cannot be published yet (live, upcoming)."""
        try:
            info = video_details(video.share_url)
        except Exception as exc:  # noqa: BLE001 - the download step reports it again if it persists
            logger.warning("[Profile %s] Không đọc được chi tiết video %s: %s", self.profile_id, video.share_url, exc)
            return video
        if info.get("live_status") in {"is_live", "is_upcoming", "post_live"}:
            logger.info("[Profile %s] Bỏ qua tạm video %s vì đang/sắp phát trực tiếp.", self.profile_id, video.aweme_id)
            return None
        timestamp = int(info.get("timestamp") or 0)
        if timestamp:
            video.create_time = timestamp
        duration = info.get("duration")
        if isinstance(duration, (int, float)) and duration > 0:
            video.duration_ms = int(duration * 1000)
        caption = str(info.get("description") or "").strip()
        title = str(info.get("title") or "").strip()
        if self.platform == "youtube":
            video.desc = video.desc or title
        else:
            video.desc = caption or video.desc
        video.author_nickname = str(info.get("uploader") or info.get("channel") or video.author_nickname)
        video.play_count = int(info.get("view_count") or video.play_count or 0)
        video.like_count = int(info.get("like_count") or 0)
        video.detailed = True
        return video

    def fetch_latest_videos(
        self,
        pages_to_fetch: int = 1,
        timeout_per_page: float = 20.0,
        page=None,
        *,
        details: bool = True,
    ) -> List[SocialVideo]:
        """The newest videos, newest first. Unseen ones get their real details when ``details``."""
        del pages_to_fetch, timeout_per_page  # one page always holds enough videos
        self.last_scan_succeeded = False
        videos = self._fetch_youtube() if self.platform == "youtube" else self._fetch_reels(page)
        videos = videos[:MAX_ITEMS_PER_SCAN]
        # Pages list the newest first but show no publish time: keep that order until yt-dlp gives the real one.
        scanned_at = int(time.time())
        for position, video in enumerate(videos):
            if not video.create_time:
                video.create_time = scanned_at - position
        self.last_scan_succeeded = True
        if not details:
            return videos

        seen = self.state.seen_ids
        lookups = 0
        result: List[SocialVideo] = []
        for video in videos:
            if video.aweme_id not in seen and lookups < MAX_DETAIL_LOOKUPS:
                lookups += 1
                detailed = self._add_details(video)
                if detailed is None:
                    continue
                video = detailed
            result.append(video)
        return result

    def get_new_videos(self, page=None) -> List[SocialVideo]:
        if not self.state.path.exists():
            self.build_start_baseline(page=page)
            return []
        videos = self.fetch_latest_videos(page=page)
        newest_seen = self.state.last_video_create_time
        new_videos = []
        for video in videos:
            if not self.state.is_new_video(video.aweme_id, video.create_time):
                continue
            if video.detailed and newest_seen and video.create_time < newest_seen - RESURFACED_MARGIN_SECONDS:
                logger.info(
                    "[Profile %s] Video %s của %s là video cũ hiện lại, đánh dấu đã thấy.",
                    self.profile_id,
                    video.aweme_id,
                    self.unique_id,
                )
                self.state.mark_seen(video.aweme_id, 0)
                continue
            if self.max_duration_sec > 0 and video.duration_seconds > self.max_duration_sec:
                continue
            new_videos.append(video)
        new_videos.sort(key=lambda video: video.create_time)
        return new_videos

    def build_start_baseline(
        self,
        latest_count: Optional[int] = None,
        page=None,
    ) -> Optional[List[SocialVideo]]:
        videos = self.fetch_latest_videos(page=page, details=False)
        if not self.last_scan_succeeded:
            return None
        newest = sorted(videos, key=lambda video: video.create_time, reverse=True)
        if latest_count is not None:
            newest = newest[:latest_count]
        self.state.replace_seen(
            [video.aweme_id for video in newest],
            max((video.create_time for video in newest), default=0),
        )
        return newest

    def mark_processed(self, video: SocialVideo) -> None:
        self.state.mark_seen(video.aweme_id, video.create_time)

    def mark_ignored(self, video: SocialVideo) -> None:
        self.state.mark_seen(video.aweme_id, video.create_time)


def _close_quietly(page) -> None:
    try:
        if page is not None and not page.is_closed():
            page.close()
    except Exception:
        pass
