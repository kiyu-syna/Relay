"""Download the video of a single public Threads post without an account.

Threads has no public video endpoint, but a post page requested the way a browser
navigates to it (Chrome TLS fingerprint and navigation headers) carries the post's
data inline, as JSON in ``<script type="application/json">`` blocks:

    pasted link -> post code -> post page -> the post's media -> progressive MP4

The progressive MP4 (``video_versions``) is H.264 with sound, so the editor opens it
without a proxy. Only the post named by the link is read: other posts on the page
(replies, related posts) are ignored. No cookies are sent or kept.
"""
from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping
from urllib.parse import parse_qsl, urljoin, urlparse

from .runtime import logger

PAGE_HOSTS = ("threads.com", "threads.net")
MEDIA_HOSTS = ("fbcdn.net", "cdninstagram.com")
MAX_REDIRECTS = 5
MAX_PAGE_CHARS = 16 * 1024**2
MAX_FILE_BYTES = 4 * 1024**3
MIN_VIDEO_BYTES = 1024
CHUNK_BYTES = 1024 * 256

_CODE = r"([A-Za-z0-9_-]{6,40})"
_JSON_SCRIPT = re.compile(r'<script type="application/json"[^>]*>(.*?)</script>', re.S)


class ThreadsError(RuntimeError):
    """A message that is safe to show to the person."""


class ThreadsCancelled(ThreadsError):
    pass


@dataclass(frozen=True)
class ThreadsVideo:
    code: str
    title: str
    uploader: str
    duration: float | None
    thumbnail: str
    urls: tuple[str, ...]
    page_url: str
    # which video of the post this is, and how many the post has
    number: int = 1
    total: int = 1


# --------------------------------------------------------------------------
# Hosts and links
# --------------------------------------------------------------------------

def _host_in(host: str, bases: tuple[str, ...]) -> bool:
    host = host.lower().rstrip(".")
    return any(host == base or host.endswith(f".{base}") for base in bases)


def is_threads_host(host: str) -> bool:
    return _host_in(host, PAGE_HOSTS)


def post_code(url: str) -> str | None:
    """The post code in ``/@user/post/CODE`` or ``/t/CODE`` links."""
    path = urlparse(url).path
    match = re.match(rf"^/@[^/]+/post/{_CODE}(?:/|$)", path) or re.match(rf"^/t/{_CODE}(?:/|$)", path)
    return match.group(1) if match else None


_COOKIE_PAIR = re.compile(r"^[A-Za-z0-9_.\-]{1,64}=[^\s;,\\\"\x00-\x1f\x7f]{0,4096}$")
_MAX_COOKIE_HEADER = 16 * 1024


def clean_cookie_header(value: str) -> str:
    """A ``name=value; name=value`` cookie header, or "" when it is not one (anything else is dropped, never sent)."""
    pairs = [part.strip() for part in str(value or "").split(";") if part.strip()]
    kept = [pair for pair in pairs if _COOKIE_PAIR.match(pair)]
    header = "; ".join(kept)
    return header if header and len(header) <= _MAX_COOKIE_HEADER else ""


class _Session:
    """The Threads cookies of the person's signed-in profile in the app, kept in memory only (never written, never logged)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._header = ""

    def set(self, value: str) -> bool:
        header = clean_cookie_header(value)
        with self._lock:
            self._header = header
        return bool(header)

    def peek(self) -> str:
        with self._lock:
            return self._header

    def clear(self) -> None:
        with self._lock:
            self._header = ""


SESSION = _Session()


def video_number(url: str) -> int:
    """Which video of the post a link asks for: ``#video=2`` is the second, anything else the first."""
    match = re.fullmatch(r"video=(\d{1,3})", urlparse(url).fragment or "")
    return max(1, int(match.group(1))) if match else 1


def _check_cancel(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise ThreadsCancelled("Đã huỷ tải video.")


def _assert_public(host: str) -> None:
    from . import douyin

    try:
        douyin.assert_public_host(host)
    except douyin.DouyinError:
        raise ThreadsError("Không kết nối được tới Threads. Kiểm tra mạng rồi thử lại.") from None


def _new_http():
    from curl_cffi import requests as curl_requests

    return curl_requests.Session(impersonate="chrome")


def _close(response) -> None:
    close = getattr(response, "close", None)
    if callable(close):
        close()


def _get(
    http,
    url: str,
    *,
    allowed: tuple[str, ...],
    headers: Mapping[str, str],
    cancel: threading.Event | None,
    stream: bool = False,
    timeout: tuple[float, float] = (15, 40),
):
    """GET that follows redirects itself, each hop checked against ``allowed`` hosts."""
    current = url
    for _hop in range(MAX_REDIRECTS + 1):
        _check_cancel(cancel)
        parsed = urlparse(current)
        if parsed.scheme != "https" or not parsed.hostname or not _host_in(parsed.hostname, allowed):
            raise ThreadsError("Link Threads chuyển hướng tới nơi không được hỗ trợ.")
        if parsed.username or parsed.password or parsed.port not in {None, 443}:
            raise ThreadsError("Link Threads chuyển hướng tới nơi không được hỗ trợ.")
        if dict(parse_qsl(parsed.query)).get("error"):
            # A missing, deleted or hidden post lands on the home page with ?error=invalid_post.
            raise ThreadsError("Bài đăng Threads này không còn tồn tại hoặc không công khai.")
        _assert_public(parsed.hostname)
        response = None
        for attempt in range(2):
            try:
                response = http.get(current, headers=dict(headers), allow_redirects=False, stream=stream, timeout=timeout)
                break
            except Exception as exc:
                if attempt == 0:
                    if cancel is not None and cancel.wait(1.0):
                        raise ThreadsCancelled("Đã huỷ tải video.") from exc
                    continue
                raise ThreadsError("Không kết nối được tới Threads. Kiểm tra mạng rồi thử lại.") from exc
        if response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("location") or response.headers.get("Location") or ""
            _close(response)
            if not location:
                raise ThreadsError("Threads trả về chuyển hướng không hợp lệ.")
            current = urljoin(current, location)
            continue
        return response, current
    raise ThreadsError("Threads chuyển hướng quá nhiều lần.")


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------

def _json_blocks(page: str) -> Iterator[Any]:
    for raw in _JSON_SCRIPT.findall(page):
        if '"code"' not in raw:
            continue
        try:
            yield json.loads(raw)
        except ValueError:
            continue


def _find_post(node: Any, code: str) -> Mapping[str, Any] | None:
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, Mapping):
            if item.get("code") == code and "media_type" in item:
                return item
            stack.extend(reversed(list(item.values())))
        elif isinstance(item, list):
            stack.extend(reversed(item))
    return None


def find_post(page: str, code: str) -> Mapping[str, Any] | None:
    """The post named by ``code``; the page also carries replies and related posts."""
    for block in _json_blocks(page):
        found = _find_post(block, code)
        if found is not None:
            return found
    return None


def _number(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _media_url(value: Any) -> str:
    url = str(value or "")
    host = urlparse(url).hostname or ""
    return url if url.startswith("https://") and _host_in(host, MEDIA_HOSTS) else ""


def _video_urls(media: Mapping[str, Any]) -> list[str]:
    versions = [item for item in media.get("video_versions") or [] if isinstance(item, Mapping)]
    versions.sort(key=lambda item: _number(item.get("width")) * _number(item.get("height")), reverse=True)
    return list(dict.fromkeys(url for url in (_media_url(item.get("url")) for item in versions) if url))


def _duration(media: Mapping[str, Any]) -> float | None:
    seconds = media.get("video_duration")
    if isinstance(seconds, (int, float)) and seconds > 0:
        return float(seconds)
    match = re.search(
        r'mediaPresentationDuration="PT(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?"', str(media.get("video_dash_manifest") or "")
    )
    if not match:
        return None
    hours, minutes, secs = (float(part or 0) for part in match.groups())
    total = hours * 3600 + minutes * 60 + secs
    return total if total > 0 else None


def _thumbnail(media: Mapping[str, Any]) -> str:
    images = media.get("image_versions2") if isinstance(media.get("image_versions2"), Mapping) else {}
    for item in images.get("candidates") or []:
        if isinstance(item, Mapping):
            url = _media_url(item.get("url"))
            if url:
                return url
    return ""


def _medias(post: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Every video of the post, in order: the post's own, then each video of its carousel."""
    found: list[Mapping[str, Any]] = [post] if _video_urls(post) else []
    for item in post.get("carousel_media") or []:
        if isinstance(item, Mapping) and _video_urls(item):
            found.append(item)
    return found


def parse_videos(post: Mapping[str, Any], code: str) -> list[ThreadsVideo]:
    """All the videos of the post (one entry each); an error when it has none."""
    medias = _medias(post)
    if not medias:
        raise ThreadsError("Bài đăng Threads này không có video để tải.")
    caption = post.get("caption") if isinstance(post.get("caption"), Mapping) else {}
    text = re.sub(r"\s+", " ", str(caption.get("text") or "")).strip()
    user = post.get("user") if isinstance(post.get("user"), Mapping) else {}
    username = str(user.get("username") or "").strip()[:120]
    page_url = f"https://www.threads.com/@{username}/post/{code}" if username else f"https://www.threads.com/t/{code}"
    many = len(medias) > 1
    return [
        ThreadsVideo(
            code=code,
            # a post with several videos gives each its own name, or the files would overwrite each other
            title=((text or f"Threads {code}")[:190] + (f" ({index})" if many else "")),
            uploader=username,
            duration=_duration(media),
            thumbnail=_thumbnail(media) or _thumbnail(post),
            urls=tuple(_video_urls(media)),
            page_url=f"{page_url}#video={index}" if many else page_url,
            number=index,
            total=len(medias),
        )
        for index, media in enumerate(medias, start=1)
    ]


def parse_post(post: Mapping[str, Any], code: str) -> ThreadsVideo:
    """The first video of the post: the post itself, or the first video in its carousel."""
    return parse_videos(post, code)[0]


# --------------------------------------------------------------------------
# Network operations
# --------------------------------------------------------------------------

_PAGE_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def fetch_video(url: str, *, http, cancel: threading.Event | None = None) -> ThreadsVideo:
    parsed = urlparse(url)
    if not parsed.hostname or not is_threads_host(parsed.hostname):
        raise ThreadsError("Link này không phải của Threads.")
    code = post_code(url)
    if not code:
        raise ThreadsError("Hãy dán link trực tiếp tới một bài đăng Threads có video.")
    # The signed-in profile's cookies go to the page only (Threads limits visitors who are not signed in); the media hosts never get them.
    cookies = SESSION.peek()
    headers = {**_PAGE_HEADERS, **({"Cookie": cookies} if cookies else {})}
    response, final = _get(http, url, allowed=PAGE_HOSTS, headers=headers, cancel=cancel, timeout=(15, 40))
    try:
        if response.status_code == 429:
            raise ThreadsError(
                "Threads đang giới hạn số lần truy cập. Hãy thử lại sau vài phút."
                if cookies else
                "Threads giới hạn khách chưa đăng nhập nên chưa tải được video này."
            )
        if response.status_code == 404:
            raise ThreadsError("Bài đăng Threads này không còn tồn tại hoặc không công khai.")
        if response.status_code >= 400:
            raise ThreadsError(f"Threads trả về lỗi {response.status_code}. Hãy thử lại sau.")
        page = response.text
    finally:
        _close(response)
    if len(page) > MAX_PAGE_CHARS:
        raise ThreadsError("Trang Threads trả về dữ liệu bất thường. Hãy thử lại sau.")
    # A /t/ link redirects to the full post address; the code is the same.
    code = post_code(final) or code
    post = find_post(page, code)
    if post is None:
        if "login" in final or "/accounts/" in final:
            raise ThreadsError("Bài đăng Threads này cần đăng nhập để xem, không thể tải.")
        raise ThreadsError("Không đọc được bài đăng Threads này. Có thể bài đã bị ẩn hoặc chỉ người theo dõi mới xem được.")
    videos = parse_videos(post, code)
    wanted = video_number(url)
    if wanted > len(videos):
        raise ThreadsError(f"Bài đăng này chỉ có {len(videos)} video.")
    return videos[wanted - 1]


def _with_http(http, work):
    own = http is None
    http = http or _new_http()
    try:
        return work(http)
    finally:
        if own:
            _close(http)


def inspect(url: str, *, cancel: threading.Event | None = None, http=None) -> dict[str, Any]:
    video = _with_http(http, lambda client: fetch_video(url, http=client, cancel=cancel))
    return {
        "url": video.page_url,
        "source": "Threads",
        "title": video.title,
        "uploader": video.uploader,
        "duration": video.duration,
        "thumbnail": video.thumbnail,
        "is_live": False,
        # how many videos the post has: the dialog turns a post with several into one line for each
        "videos": video.total,
    }


def _safe_name(text: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:80].strip(" .") or "Threads"


def download(
    url: str,
    directory: Path,
    progress: Callable[[dict[str, Any]], None] | None = None,
    cancel: threading.Event | None = None,
    *,
    validate: Callable[[Path], bool],
    http=None,
) -> dict[str, Any]:
    """Download the post's video into ``directory``; return its file details."""

    def work(client) -> dict[str, Any]:
        video = fetch_video(url, http=client, cancel=cancel)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"{_safe_name(video.title)} [{video.code}].mp4"
        partial = target.with_name(target.name + ".part")
        last_error: BaseException | None = None
        for index, media_url in enumerate(video.urls[:4]):
            _check_cancel(cancel)
            try:
                written = _stream_to_file(client, media_url, partial, progress, cancel)
                has_audio = validate(partial)
                partial.replace(target)
                return {
                    "path": str(target), "name": target.name, "bytes": written, "title": video.title,
                    "has_audio": has_audio, "source": "Threads",
                }
            except ThreadsCancelled:
                partial.unlink(missing_ok=True)
                raise
            except Exception as exc:
                last_error = exc
                partial.unlink(missing_ok=True)
                logger.info("Threads media candidate %d failed: %s", index + 1, str(exc)[:200])
        if isinstance(last_error, ThreadsError):
            raise last_error
        raise ThreadsError("Không tải được file video từ Threads. Hãy thử lại sau.")

    return _with_http(http, work)


def _stream_to_file(
    http, media_url: str, partial: Path,
    progress: Callable[[dict[str, Any]], None] | None, cancel: threading.Event | None,
) -> int:
    headers = {"Accept": "*/*", "Accept-Encoding": "identity", "Referer": "https://www.threads.com/"}
    response, _final = _get(http, media_url, allowed=MEDIA_HOSTS, headers=headers, cancel=cancel, stream=True, timeout=(15, 60))
    try:
        if response.status_code >= 400:
            raise ThreadsError(f"Máy chủ video trả về lỗi {response.status_code}.")
        content_type = str(response.headers.get("content-type") or "").lower()
        if "text/html" in content_type or "json" in content_type:
            raise ThreadsError("Máy chủ không trả về file video.")
        total = _number(response.headers.get("content-length"))
        if total > MAX_FILE_BYTES:
            raise ThreadsError("Video quá lớn để tải (tối đa 4 GB).")
        written = 0
        started = time.monotonic()
        last_report = 0.0
        with partial.open("wb") as handle:
            for chunk in response.iter_content(CHUNK_BYTES):
                _check_cancel(cancel)
                if not chunk:
                    continue
                handle.write(chunk)
                written += len(chunk)
                if written > MAX_FILE_BYTES:
                    raise ThreadsError("Video quá lớn để tải (tối đa 4 GB).")
                now = time.monotonic()
                if progress is not None and now - last_report >= 0.25:
                    last_report = now
                    fraction = (written / total) if total else 0.0
                    progress({
                        "status": "downloading",
                        "progress": round(min(97.0, fraction * 97.0), 1),
                        "downloaded_bytes": written,
                        "total_bytes": total,
                        "speed": written / max(now - started, 0.001),
                    })
        if written < MIN_VIDEO_BYTES:
            raise ThreadsError("File tải về quá nhỏ.")
        if progress is not None:
            progress({"status": "processing", "progress": 98.0})
        return written
    finally:
        _close(response)
