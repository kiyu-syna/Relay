"""Download a single public video from a pasted link into the media library.

Scope is deliberately small: one video per link, public content only, no
account login and no personal browser cookies. Anything a link points at is
checked twice: the host must belong to a supported source, and the downloader
is restricted to that source's single-video extractors so a redirect can never
send the backend to an arbitrary site.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from .runtime import logger


MAX_FILE_BYTES = 4 * 1024**3
MIN_FREE_BYTES = 1024**3
MAX_HEIGHT = 1080
MAX_ATTEMPTS = 3
MAX_JOB_RECORDS = 64
MAX_CONCURRENT_DOWNLOADS = 2
MAX_PENDING_JOBS = 40
JOB_RECORD_TTL_SECONDS = 3600

# Host suffix -> source label. Subdomains match (m.youtube.com, vm.tiktok.com).
SUPPORTED_HOSTS: dict[str, str] = {
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "tiktok.com": "TikTok",
    "bilibili.com": "Bilibili",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook",
    "instagram.com": "Instagram",
    "x.com": "X",
    "twitter.com": "X",
    "t.co": "X",
    "streamable.com": "Streamable",
    "douyin.com": "Douyin",
    "iesdouyin.com": "Douyin",
    "threads.com": "Threads",
    "threads.net": "Threads",
}

# Exact (case-insensitive) extractor keys that may run. Playlist, channel,
# search, live and account extractors are intentionally absent.
ALLOWED_EXTRACTORS = [
    "Youtube", "YoutubeClip", "YoutubeYtBe",
    "TikTok", "TikTokVM",
    "BiliBili", "BiliBiliPlayer", "BiliIntl",
    "Facebook", "FacebookReel", "FacebookPluginsVideo", "FacebookRedirectURL",
    "Instagram",
    "Twitter", "TwitterShortener",
    "Streamable",
]

_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# ASCII only: Chinese share text runs straight on after the link with no space.
_URL_PATTERN = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+", re.IGNORECASE)

_NON_RETRYABLE_MARKERS = (
    "private video", "video unavailable", "this video is not available", "has been removed",
    "has been deleted", "account is private", "members-only", "age-restricted", "sign in to confirm",
    "login required", "log in", "copyright", "not available in your country", "geo", "drm",
    "unsupported url", "no suitable extractor", "is not a valid url", "live event",
)
_RETRYABLE_MARKERS = (
    "403", "429", "timed out", "timeout", "connection", "temporary", "reset by peer", "http error 5",
    "unable to download", "incomplete read", "ssl", "remote end closed", "expired",
)

ProgressCallback = Callable[[dict[str, Any]], None]


class VideoDownloadError(RuntimeError):
    """A message that is safe to show to the user."""

    def __init__(self, message: str = "", code: str = "") -> None:
        super().__init__(message)
        self.code = code


class VideoDownloadCancelled(VideoDownloadError):
    pass


@dataclass(frozen=True)
class VideoLink:
    url: str
    source: str


def _source_for_host(hostname: str) -> str:
    host = hostname.lower().rstrip(".")
    for domain, label in SUPPORTED_HOSTS.items():
        if host == domain or host.endswith(f".{domain}"):
            return label
    return ""


def validate_link(value: str) -> VideoLink:
    """Return the first supported https link found in pasted text."""
    text = str(value or "").replace("​", "").replace("﻿", "").strip()
    if not text:
        raise VideoDownloadError("Hãy dán link video trước.")
    candidates = [match.rstrip(".,;:!?)]}") for match in _URL_PATTERN.findall(text)]
    if not candidates and re.match(r"^[\w.-]+\.[a-z]{2,}(/|$)", text, re.IGNORECASE):
        candidates = [f"https://{text.split()[0]}"]
    if not candidates:
        raise VideoDownloadError("Link không hợp lệ. Hãy dán đường dẫn bắt đầu bằng https://")
    chosen = next((item for item in candidates if _source_for_host(urlparse(item).hostname or "")), candidates[0])
    parsed = urlparse(chosen)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise VideoDownloadError("Link không hợp lệ. Hãy dán đường dẫn bắt đầu bằng https://")
    if parsed.username or parsed.password or parsed.port not in {None, 80, 443}:
        raise VideoDownloadError("Link không hợp lệ. Hãy dán đường dẫn bắt đầu bằng https://")
    source = _source_for_host(parsed.hostname)
    if not source:
        raise VideoDownloadError(
            "Nguồn này chưa được hỗ trợ. Hỗ trợ YouTube, TikTok, Douyin, Facebook, Bilibili, Instagram, Threads, X và Streamable."
        )
    return VideoLink(url=chosen if parsed.scheme.lower() == "https" else chosen.replace("http://", "https://", 1), source=source)


def format_selector(source: str) -> str:
    """Prefer H.264 with sound so the editor can preview it without a proxy."""
    progressive = f"b[height<={MAX_HEIGHT}][vcodec!=none][acodec!=none]"
    split_h264 = f"bv*[height<={MAX_HEIGHT}][vcodec^=avc1]+ba[ext=m4a]"
    split_any = f"bv*[height<={MAX_HEIGHT}]+ba"
    tail = f"b[vcodec!=none][acodec!=none]/bv*+ba/b[height<={MAX_HEIGHT}]/b"
    if source in {"TikTok", "Instagram", "Facebook", "X"}:
        # These sources often rank a sound-less high-bitrate stream first.
        return "/".join((progressive, split_h264, split_any, tail))
    return "/".join((split_h264, split_any, progressive, tail))


def _load_yt_dlp():
    try:
        import yt_dlp
    except ImportError as exc:
        raise VideoDownloadError("Tính năng tải video chưa sẵn sàng trong bản cài đặt này.") from exc
    return yt_dlp


def extractor_patterns(keys: list[str]) -> list[str]:
    """yt-dlp's ``allowed_extractors`` patterns for extractor class keys.

    yt-dlp matches the whole lower-case extractor *name*, which is not always the class key
    (``FacebookReel`` is ``facebook:reel``, ``TikTokVM`` is ``vm.tiktok``).
    """
    from yt_dlp.extractor import get_info_extractor

    patterns = []
    for key in keys:
        try:
            name = str(get_info_extractor(key).IE_NAME)
        except Exception:  # noqa: BLE001 - an extractor this yt-dlp version does not have
            continue
        patterns.append(re.escape(name.lower()))
    return patterns


def _ffmpeg_location() -> str | None:
    try:
        from .ffmpeg_utils import find_ffmpeg_binary
        found = find_ffmpeg_binary()
    except Exception:
        found = None
    return found


class _QuietLogger:
    def debug(self, _message): pass
    def info(self, _message): pass
    def warning(self, _message): pass
    def error(self, _message): pass


def _options(*, impersonate: bool = False) -> dict[str, Any]:
    options: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 3,
        "fragment_retries": 3,
        "extractor_retries": 2,
        "file_access_retries": 3,
        "windowsfilenames": True,
        "logger": _QuietLogger(),
        "allowed_extractors": extractor_patterns(ALLOWED_EXTRACTORS),
        # TikTok's page markup is intermittently unavailable; an empty app profile
        # makes the extractor try its app API first.
        "extractor_args": {"tiktok": {"app_info": [""]}},
        "max_filesize": MAX_FILE_BYTES,
    }
    ffmpeg = _ffmpeg_location()
    if ffmpeg:
        options["ffmpeg_location"] = ffmpeg
    if impersonate and importlib.util.find_spec("curl_cffi") is not None:
        from yt_dlp.networking.impersonate import ImpersonateTarget
        options["impersonate"] = ImpersonateTarget.from_str("chrome")
    return options


def friendly_error(exc: BaseException) -> str:
    message = _ANSI_ESCAPE.sub("", str(exc)).lower()
    if "private" in message or "login" in message or "log in" in message or "sign in" in message:
        return "Video này riêng tư hoặc cần đăng nhập, không thể tải."
    if "not available in your country" in message or "geo" in message or "ip address is blocked" in message:
        return "Video này bị giới hạn khu vực nên không thể tải."
    if "no video could be found" in message or "no video formats" in message or "there is no video" in message:
        return "Bài đăng này không có video để tải."
    if "cannot parse data" in message or "unable to extract" in message:
        return "Nguồn video vừa thay đổi nên chưa tải được link này. Hãy thử lại sau hoặc cập nhật ứng dụng."
    if "removed" in message or "deleted" in message or "unavailable" in message or "not available" in message:
        return "Video không còn tồn tại hoặc không khả dụng."
    if "live" in message and "event" in message:
        return "Không thể tải video đang phát trực tiếp."
    if "unsupported url" in message or "no suitable extractor" in message:
        return "Link này không phải là một video đơn lẻ. Hãy dán link trực tiếp tới video."
    if "429" in message or "too many requests" in message:
        return "Nguồn đang giới hạn số lần truy cập. Hãy thử lại sau vài phút."
    if "larger than max-filesize" in message or "max-filesize" in message:
        return "Video quá lớn để tải (tối đa 4 GB)."
    if any(marker in message for marker in ("timed out", "timeout", "connection", "network", "getaddrinfo", "ssl")):
        return "Không kết nối được tới nguồn video. Kiểm tra mạng rồi thử lại."
    return "Không tải được video từ link này. Hãy kiểm tra link rồi thử lại."


def _is_retryable(exc: BaseException) -> bool:
    message = _ANSI_ESCAPE.sub("", str(exc)).lower()
    if any(marker in message for marker in _NON_RETRYABLE_MARKERS):
        return False
    return any(marker in message for marker in _RETRYABLE_MARKERS) or isinstance(exc, (ConnectionError, TimeoutError))


def _safe_thumbnail(info: dict[str, Any]) -> str:
    candidates = [info.get("thumbnail")]
    for entry in info.get("thumbnails") or []:
        if isinstance(entry, dict):
            candidates.append(entry.get("url"))
    for value in candidates:
        if isinstance(value, str) and value.lower().startswith("https://"):
            return value
    return ""


def _wait(cancel: threading.Event | None, seconds: float) -> None:
    if cancel is not None:
        if cancel.wait(seconds):
            raise VideoDownloadCancelled("Đã huỷ tải video.")
    else:
        time.sleep(seconds)


def _check(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise VideoDownloadCancelled("Đã huỷ tải video.")


def _expand_short_link(link: VideoLink, cancel: threading.Event | None = None, *, http=None) -> VideoLink:
    """Resolve an fb.watch short link to its facebook.com page, one validated hop.

    The downloader is restricted to single-video extractors, which excludes the generic
    redirect-following one, so the hop is taken here and must land on facebook.com.
    """
    host = (urlparse(link.url).hostname or "").lower().rstrip(".")
    if host != "fb.watch":
        return link
    _check(cancel)
    own = http is None
    try:
        if own:
            from . import douyin

            douyin.assert_public_host(host)
            http = douyin._new_http()
        try:
            response = http.get(link.url, allow_redirects=False, timeout=20)
        except Exception as exc:
            raise VideoDownloadError("Không kết nối được tới Facebook. Kiểm tra mạng rồi thử lại.") from exc
        location = str(response.headers.get("location") or response.headers.get("Location") or "")
    finally:
        if own and http is not None:
            http.close()
    target = urlparse(location)
    target_host = (target.hostname or "").lower().rstrip(".")
    if (
        response.status_code not in {301, 302, 303, 307, 308}
        or target.scheme != "https"
        or not (target_host == "facebook.com" or target_host.endswith(".facebook.com"))
        or target.username or target.password or target.port not in {None, 443}
    ):
        raise VideoDownloadError("Link Facebook rút gọn này không dẫn tới một video có thể tải.")
    return VideoLink(url=location, source="Facebook")


def _douyin_failure(exc: BaseException) -> VideoDownloadError:
    from . import douyin

    if isinstance(exc, douyin.DouyinCancelled):
        return VideoDownloadCancelled(str(exc))
    if isinstance(exc, douyin.DouyinSessionRequired):
        return VideoDownloadError(str(exc), code="douyin_session")
    return VideoDownloadError(str(exc))


def _inspect_douyin(link: VideoLink, cancel: threading.Event | None) -> dict[str, Any]:
    from . import douyin

    if douyin.SESSIONS.peek() is None:
        # Not an error: the app mints a guest session and asks again.
        return {
            "url": link.url, "source": "Douyin", "title": "", "uploader": "", "duration": None,
            "thumbnail": "", "is_live": False, "session_required": True,
        }
    try:
        return douyin.inspect(link.url, cancel=cancel)
    except douyin.DouyinSessionRequired:
        return {
            "url": link.url, "source": "Douyin", "title": "", "uploader": "", "duration": None,
            "thumbnail": "", "is_live": False, "session_required": True,
        }
    except douyin.DouyinError as exc:
        raise _douyin_failure(exc) from exc


def _threads_failure(exc: BaseException) -> VideoDownloadError:
    from . import threads_video

    if isinstance(exc, threads_video.ThreadsCancelled):
        return VideoDownloadCancelled(str(exc))
    return VideoDownloadError(str(exc))


def inspect_link(value: str, cancel: threading.Event | None = None) -> dict[str, Any]:
    """Read title, length and thumbnail without downloading the media."""
    link = validate_link(value)
    if link.source == "Douyin":
        return _inspect_douyin(link, cancel)
    if link.source == "Threads":
        from . import threads_video

        try:
            return threads_video.inspect(link.url, cancel=cancel)
        except threads_video.ThreadsError as exc:
            raise _threads_failure(exc) from exc
    link = _expand_short_link(link, cancel)
    yt_dlp = _load_yt_dlp()
    last_error: BaseException | None = None
    for attempt in range(MAX_ATTEMPTS):
        _check(cancel)
        try:
            with yt_dlp.YoutubeDL(_options(impersonate=attempt > 0)) as downloader:
                info = downloader.extract_info(link.url, download=False)
        except yt_dlp.utils.DownloadError as exc:
            last_error = exc
            if attempt + 1 >= MAX_ATTEMPTS or not _is_retryable(exc):
                raise VideoDownloadError(friendly_error(exc)) from exc
            _wait(cancel, 1.2 * (attempt + 1))
            continue
        if not isinstance(info, dict) or info.get("_type") in {"playlist", "multi_video"} or info.get("entries"):
            raise VideoDownloadError("Link này không phải là một video đơn lẻ. Hãy dán link trực tiếp tới video.")
        duration = info.get("duration")
        return {
            "url": link.url,
            "source": link.source,
            "title": str(info.get("title") or "Video").strip()[:200] or "Video",
            "uploader": str(info.get("uploader") or info.get("channel") or "").strip()[:120],
            "duration": float(duration) if isinstance(duration, (int, float)) else None,
            "thumbnail": _safe_thumbnail(info),
            "is_live": bool(info.get("is_live")),
        }
    raise VideoDownloadError(friendly_error(last_error or RuntimeError()))


def read_video_details(value: str, cancel: threading.Event | None = None) -> dict[str, Any]:
    """Publish time, length, caption and live state of one yt-dlp video, without the media.

    Channel tracking uses it to date the videos it finds; the link goes through the same host
    and extractor checks as a pasted one.
    """
    link = _expand_short_link(validate_link(value), cancel)
    yt_dlp = _load_yt_dlp()
    last_error: BaseException | None = None
    for attempt in range(MAX_ATTEMPTS):
        _check(cancel)
        try:
            with yt_dlp.YoutubeDL(_options(impersonate=attempt > 0)) as reader:
                info = reader.extract_info(link.url, download=False)
        except yt_dlp.utils.DownloadError as exc:
            last_error = exc
            if attempt + 1 >= MAX_ATTEMPTS or not _is_retryable(exc):
                raise VideoDownloadError(friendly_error(exc)) from exc
            _wait(cancel, 1.2 * (attempt + 1))
            continue
        if not isinstance(info, dict) or info.get("entries"):
            raise VideoDownloadError("Link này không phải là một video đơn lẻ.")
        keys = ("id", "title", "description", "timestamp", "duration", "uploader", "channel",
                "view_count", "like_count", "live_status")
        return {key: info.get(key) for key in keys}
    raise VideoDownloadError(friendly_error(last_error or RuntimeError()))


def _final_path(directory: Path, info: dict[str, Any], downloader) -> Path:
    candidates: list[str] = []
    for item in info.get("requested_downloads") or []:
        if isinstance(item, dict):
            candidates.append(str(item.get("filepath") or ""))
    try:
        candidates.append(downloader.prepare_filename(info))
    except Exception:
        pass
    for value in candidates:
        if value and Path(value).is_file():
            return Path(value)
        merged = Path(value).with_suffix(".mp4") if value else None
        if merged and merged.is_file():
            return merged
    finished = [
        path for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() not in {".part", ".ytdl", ".temp", ".json", ".webp", ".jpg", ".jpeg", ".png"}
        and not re.search(r"\.f\d+\.", path.name)
    ]
    if not finished:
        raise VideoDownloadError("Tải xong nhưng không tìm thấy file video.")
    return max(finished, key=lambda path: path.stat().st_mtime)


def _validate_media(path: Path) -> bool:
    """Require a picture track; return whether sound is present."""
    from .ffmpeg_utils import resolve_ffprobe
    import json
    import subprocess

    try:
        completed = subprocess.run(
            [resolve_ffprobe(), "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        streams = json.loads(completed.stdout or "{}").get("streams") or []
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise VideoDownloadError("Không đọc được file video vừa tải.") from exc
    kinds = {str(stream.get("codec_type")) for stream in streams}
    if "video" not in kinds:
        raise VideoDownloadError("File tải về không có hình ảnh. Hãy thử link khác.")
    return "audio" in kinds


def download_link(
    value: str,
    directory: Path,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, Any]:
    """Download one video into ``directory`` and return its file details."""
    link = validate_link(value)
    directory.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(directory).free < MIN_FREE_BYTES:
        raise VideoDownloadError("Ổ đĩa còn trống quá ít để tải video. Hãy giải phóng dung lượng rồi thử lại.")
    if link.source == "Douyin":
        from . import douyin

        try:
            return douyin.download(link.url, directory, progress, cancel, validate=_validate_media)
        except douyin.DouyinError as exc:
            raise _douyin_failure(exc) from exc
    if link.source == "Threads":
        from . import threads_video

        try:
            return threads_video.download(link.url, directory, progress, cancel, validate=_validate_media)
        except threads_video.ThreadsError as exc:
            raise _threads_failure(exc) from exc
    link = _expand_short_link(link, cancel)
    yt_dlp = _load_yt_dlp()

    def report(**fields: Any) -> None:
        if progress is not None:
            progress(fields)

    stream_state = {"seen": set(), "done": 0}

    def hook(event: dict[str, Any]) -> None:
        _check(cancel)
        status = event.get("status")
        filename = str(event.get("filename") or "")
        info = event.get("info_dict") or {}
        expected = max(1, len(info.get("requested_formats") or [None]))
        if status == "downloading":
            stream_state["seen"].add(filename)
            total = event.get("total_bytes") or event.get("total_bytes_estimate") or 0
            downloaded = event.get("downloaded_bytes") or 0
            fraction = (downloaded / total) if total else 0.0
            overall = (len(stream_state["seen"]) - 1 + min(1.0, fraction)) / expected
            report(
                status="downloading",
                progress=round(min(97.0, overall * 97.0), 1),
                downloaded_bytes=int(downloaded),
                total_bytes=int(total) if total else 0,
                speed=float(event.get("speed") or 0),
            )
        elif status == "finished":
            report(status="processing", progress=min(98.0, 97.0 * len(stream_state["seen"]) / expected))

    last_error: BaseException | None = None
    for attempt in range(MAX_ATTEMPTS):
        _check(cancel)
        for leftover in directory.iterdir():
            if leftover.is_file():
                leftover.unlink(missing_ok=True)
        stream_state["seen"].clear()
        options = _options(impersonate=attempt > 0)
        options.update({
            "format": format_selector(link.source),
            "merge_output_format": "mp4",
            "outtmpl": str(directory / "%(title).80B [%(id)s].%(ext)s"),
            "progress_hooks": [hook],
            "continuedl": True,
        })
        try:
            with yt_dlp.YoutubeDL(options) as downloader:
                info = downloader.extract_info(link.url, download=True)
                if not isinstance(info, dict) or info.get("entries"):
                    raise VideoDownloadError("Link này không phải là một video đơn lẻ. Hãy dán link trực tiếp tới video.")
                path = _final_path(directory, info, downloader)
        except (VideoDownloadCancelled, VideoDownloadError):
            raise
        except BaseException as exc:  # yt-dlp's own cancellation derives from BaseException
            if cancel is not None and cancel.is_set():
                raise VideoDownloadCancelled("Đã huỷ tải video.") from exc
            if not isinstance(exc, Exception):
                raise
            last_error = exc
            logger.info("Video link download attempt %d failed: %s", attempt + 1, _ANSI_ESCAPE.sub("", str(exc))[:300])
            if attempt + 1 >= MAX_ATTEMPTS or not _is_retryable(exc):
                raise VideoDownloadError(friendly_error(exc)) from exc
            _wait(cancel, 1.5 * (attempt + 1))
            continue
        report(status="processing", progress=99.0)
        has_audio = _validate_media(path)
        return {
            "path": str(path),
            "name": path.name,
            "bytes": path.stat().st_size,
            "title": str(info.get("title") or path.stem),
            "has_audio": has_audio,
            "source": link.source,
        }
    raise VideoDownloadError(friendly_error(last_error or RuntimeError()))


def resolve_save_dir(value: str) -> Path | None:
    """The folder a person chose for their downloads, or None for the app's own folder."""
    text = str(value or "").strip()
    if not text:
        return None
    if "\x00" in text or len(text) > 1024 or text.startswith(("\\\\", "//")):
        raise VideoDownloadError("Thư mục lưu không hợp lệ.")
    path = Path(text)
    if not path.is_absolute() or ".." in path.parts:
        raise VideoDownloadError("Thư mục lưu không hợp lệ.")
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        raise VideoDownloadError("Thư mục lưu không tồn tại. Hãy chọn lại thư mục.") from None
    if not resolved.is_dir():
        raise VideoDownloadError("Thư mục lưu không hợp lệ.")
    if resolved.parent == resolved:
        raise VideoDownloadError("Hãy chọn một thư mục cụ thể, không phải ổ đĩa.")
    if not os.access(resolved, os.W_OK):
        raise VideoDownloadError("Không có quyền ghi vào thư mục đã chọn.")
    try:
        # The editor can only open files under paths its media registry accepts.
        from .ffmpeg_utils import canonical_path

        canonical_path(str(resolved))
    except (ValueError, OSError):
        raise VideoDownloadError("Thư mục này không dùng được để lưu video. Hãy chọn thư mục khác.") from None
    return resolved


_RESERVED_NAMES = {"con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))}
MAX_NAME_LENGTH = 120


def clean_file_name(value: Any) -> str:
    """The name a person typed for a video, made safe to be a file name; empty when nothing usable is left."""
    text = re.sub("[" + "".join(map(chr, [*range(32), 127])) + r'<>:"/\\|?*]+', " ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip(" .")
    # A name that ends in an extension of its own would double it; the file keeps the extension it was downloaded with.
    text = re.sub(r"\.(mp4|mkv|webm|mov|m4v|avi)$", "", text, flags=re.IGNORECASE).strip(" .")
    text = text[:MAX_NAME_LENGTH].strip(" .")
    if text.split(".")[0].lower() in _RESERVED_NAMES:
        text = f"_{text}"
    return text


def _renamed(path: Path, name: str) -> Path:
    """Give a downloaded file the name asked for (its extension stays), without overwriting another file."""
    destination = path.with_name(f"{name}{path.suffix}")
    if destination == path:
        return path
    destination = _unique_destination(path.parent, destination.name)
    try:
        os.replace(path, destination)
    except OSError:
        return path
    return destination


def _unique_destination(directory: Path, name: str) -> Path:
    candidate = directory / name
    stem, suffix = candidate.stem, candidate.suffix
    counter = 2
    while candidate.exists() or candidate.with_name(candidate.name + ".part").exists():
        candidate = directory / f"{stem} ({counter}){suffix}"
        counter += 1
    return candidate


def _move_into(directory: Path, source: str) -> Path:
    """Move a finished download into the chosen folder without ever overwriting a file."""
    origin = Path(source)
    destination = _unique_destination(directory, origin.name)
    try:
        os.replace(origin, destination)
    except OSError:
        # Another drive: copy beside the final name, then rename so no half file is ever visible.
        partial = destination.with_name(destination.name + ".part")
        try:
            shutil.copy2(origin, partial)
            os.replace(partial, destination)
        except OSError as exc:
            partial.unlink(missing_ok=True)
            raise VideoDownloadError("Không lưu được file vào thư mục đã chọn. Kiểm tra dung lượng và quyền ghi.") from exc
        origin.unlink(missing_ok=True)
    return destination


class VideoDownloadService:
    """Tracks background link downloads: a first-in first-out queue, a few at a time."""

    def __init__(
        self,
        *,
        directory: Callable[[], Path],
        reserve: Callable[[str], Any] | None = None,
        approve: Callable[[str], Any] | None = None,
        inspector: Callable[..., dict[str, Any]] = inspect_link,
        downloader: Callable[..., dict[str, Any]] = download_link,
        max_concurrent: int = MAX_CONCURRENT_DOWNLOADS,
        retry_delay: float = 1.0,
    ) -> None:
        self._directory = directory
        self.reserve = reserve
        self.approve = approve
        self._inspect = inspector
        self._download = downloader
        self._max_concurrent = max(1, max_concurrent)
        self._retry_delay = retry_delay
        self._jobs: dict[str, dict[str, Any]] = {}
        self._queue: deque[str] = deque()
        self._running = 0
        self._closed = False
        self._lock = threading.Lock()

    def inspect(self, value: str) -> dict[str, Any]:
        return self._inspect(value)

    def start(self, value: str, save_dir: str = "", file_name: str = "") -> dict[str, Any]:
        link = validate_link(value)
        if link.source == "Douyin":
            from . import douyin

            if douyin.SESSIONS.peek() is None:
                raise VideoDownloadError("Cần tạo phiên Douyin trước khi tải.", code="douyin_session")
        folder = resolve_save_dir(save_dir)
        folder_text = str(folder) if folder else ""
        with self._lock:
            if self._closed:
                raise VideoDownloadError("Ứng dụng đang đóng, không thể tải thêm.")
            for existing in self._jobs.values():
                if (
                    existing["url"] == link.url
                    and existing["save_dir"] == folder_text
                    and existing["status"] in {"queued", "downloading", "processing"}
                ):
                    return self._snapshot(existing)
            pending = sum(job["status"] in {"queued", "downloading", "processing"} for job in self._jobs.values())
            if pending >= MAX_PENDING_JOBS:
                raise VideoDownloadError("Hàng đợi tải đã đầy. Hãy đợi các video đang tải xong.")
            job_id = f"dl_{uuid.uuid4().hex[:16]}"
            self._prune()
            self._jobs[job_id] = {
                "id": job_id, "status": "queued", "progress": 0.0, "source": link.source, "url": link.url,
                "downloaded_bytes": 0, "total_bytes": 0, "speed": 0.0, "error": "", "error_code": "", "file": None,
                "save_dir": folder_text, "created_at": time.time(), "cancel": threading.Event(),
                "file_name": clean_file_name(file_name),
            }
            self._queue.append(job_id)
            snapshot = self._snapshot(self._jobs[job_id])
        self._pump()
        return snapshot

    @staticmethod
    def _snapshot(job: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in job.items() if key != "cancel"}

    def _pump(self) -> None:
        """Start queued jobs while there is room; admission failures leave the job waiting."""
        retry = False
        with self._lock:
            while self._queue and self._running < self._max_concurrent and not self._closed:
                job_id = self._queue[0]
                job = self._jobs.get(job_id)
                if job is None or job["status"] != "queued":
                    self._queue.popleft()
                    continue
                if job["cancel"].is_set():
                    self._queue.popleft()
                    job.update({"status": "cancelled", "error": ""})
                    continue
                lease = None
                if self.reserve is not None:
                    try:
                        lease = self.reserve(f"video-download:{job_id}")
                    except VideoDownloadError:
                        retry = True
                        break
                    if lease is not None:
                        job["cancel"] = lease.cancel
                self._queue.popleft()
                job["status"] = "downloading"
                self._running += 1
                thread = threading.Thread(
                    target=self._run, args=(job_id, lease), name=f"link-download-{job_id}", daemon=True,
                )
                try:
                    thread.start()
                except Exception:
                    self._running -= 1
                    job.update({"status": "failed", "error": "Không bắt đầu được tác vụ tải."})
                    if lease is not None:
                        lease.release()
        if retry:
            timer = threading.Timer(self._retry_delay, self._pump)
            timer.daemon = True
            timer.start()

    def _update(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job["status"] not in {"completed", "failed", "cancelled"}:
                job.update(fields)

    def _run(self, job_id: str, lease: Any) -> None:
        with self._lock:
            job = self._jobs[job_id]
            url, cancel, save_dir = job["url"], job["cancel"], job["save_dir"]
            file_name = job.get("file_name") or ""
        target = self._directory() / job_id
        try:
            result = self._download(url, target, lambda fields: self._update(job_id, **fields), cancel)
            final_path = result["path"]
            if file_name:
                final_path = str(_renamed(Path(final_path), file_name))
            if save_dir:
                final_path = str(_move_into(Path(save_dir), final_path))
                shutil.rmtree(target, ignore_errors=True)
            if self.approve is not None:
                try:
                    self.approve(final_path)
                except Exception as exc:
                    if not save_dir:
                        Path(final_path).unlink(missing_ok=True)
                        raise VideoDownloadError("Không thể xác minh file video vừa tải.") from exc
                    # The person's own folder: never delete what was saved there.
                    raise VideoDownloadError(
                        "Video đã lưu vào thư mục đã chọn nhưng không thể thêm vào thư viện. Hãy nhập file thủ công."
                    ) from exc
            name = Path(final_path).name
            record = {
                "id": uuid.uuid4().hex,
                "name": name,
                "mime": "video/mp4" if name.lower().endswith(".mp4") else "video/*",
                "bytes": result["bytes"],
                "path": final_path,
                "createdAt": int(time.time() * 1000),
                "title": file_name or result.get("title") or name,
                "hasAudio": bool(result.get("has_audio", True)),
            }
            with self._lock:
                self._jobs[job_id].update({"status": "completed", "progress": 100.0, "file": record, "speed": 0.0})
        except VideoDownloadCancelled:
            shutil.rmtree(target, ignore_errors=True)
            with self._lock:
                self._jobs[job_id].update({"status": "cancelled", "error": "", "speed": 0.0})
        except VideoDownloadError as exc:
            shutil.rmtree(target, ignore_errors=True)
            with self._lock:
                self._jobs[job_id].update({"status": "failed", "error": str(exc), "error_code": exc.code, "speed": 0.0})
        except Exception as exc:
            logger.exception("Unexpected video link download failure: %s", exc)
            shutil.rmtree(target, ignore_errors=True)
            with self._lock:
                self._jobs[job_id].update({
                    "status": "failed", "speed": 0.0,
                    "error": "Không tải được video từ link này. Hãy kiểm tra link rồi thử lại.",
                })
        finally:
            if lease is not None:
                lease.release()
            with self._lock:
                self._running -= 1
            self._pump()

    def _prune(self) -> None:
        now = time.time()
        finished = {"completed", "failed", "cancelled"}
        for job_id, job in list(self._jobs.items()):
            if job["status"] in finished and now - job["created_at"] > JOB_RECORD_TTL_SECONDS:
                del self._jobs[job_id]
        for job_id, job in sorted(self._jobs.items(), key=lambda item: item[1]["created_at"]):
            if len(self._jobs) <= MAX_JOB_RECORDS:
                break
            if job["status"] in finished:
                del self._jobs[job_id]

    def get(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            return self._snapshot(job)

    def cancel(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            job["cancel"].set()
            if job["status"] == "queued":
                # Never started: finish it here instead of waiting for a worker.
                try:
                    self._queue.remove(job_id)
                except ValueError:
                    pass
                job.update({"status": "cancelled", "error": "", "speed": 0.0})
        return {"ok": True}

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            for job in self._jobs.values():
                job["cancel"].set()
                if job["status"] == "queued":
                    job["status"] = "cancelled"
            self._queue.clear()


def default_directory() -> Path:
    from .runtime import runtime_dir
    return runtime_dir() / "media" / "video-downloads"
