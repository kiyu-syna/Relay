"""Download a single public Douyin video without an account.

Douyin refuses plain HTTP clients. The detail endpoint only answers requests that
carry a visitor identity minted by a real browser (the ``UIFID_TEMP`` and
``s_v_web_id`` guest cookies) plus signatures computed from it. The desktop app
mints that guest identity once, in an isolated browser window, and hands the
cookies here; everything after that is ordinary signed HTTP with a Chrome-like
TLS fingerprint:

    pasted link -> video id -> signed detail request -> media URL -> download

Only guest cookies are kept. Login cookies are dropped on arrival, no personal
browser profile is read, and no verification challenge is solved here: when the
site asks for one, the desktop app shows its window to the person.

The signing algorithms live in ``dynasub.vendor.douyin`` (Apache-2.0, adapted
from a public project; see its NOTICE.md). Everything in this file is original.
"""
from __future__ import annotations

import ipaddress
import json
import random
import re
import socket
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlparse

from .runtime import logger
from .vendor.douyin import websign
from .vendor.douyin.abogus import ABogus, browser_info_from_screen

DETAIL_URL = "https://www.douyin.com/aweme/v1/web/aweme/detail/"
HOME_URL = "https://www.douyin.com/"
ALLOWED_PAGE_HOSTS = ("douyin.com", "iesdouyin.com")
MAX_REDIRECTS = 5
MAX_FILE_BYTES = 4 * 1024**3
MIN_VIDEO_BYTES = 1024
CHUNK_BYTES = 1024 * 256
IMPERSONATE = "chrome150"

# Cookies that identify a logged-in account. They are never stored or sent.
_ACCOUNT_COOKIES = frozenset({
    "sessionid", "sessionid_ss", "sid_tt", "sid_guard", "sid_ucp_v1", "ssid_ucp_v1", "uid_tt", "uid_tt_ss",
    "passport_auth_status", "passport_auth_status_ss", "passport_assist_user", "login_time", "is_staff_user",
})
_AWEME_ID = r"([0-9]{10,25})"
_MS_TOKEN_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+-"


class DouyinError(RuntimeError):
    """A message that is safe to show to the person."""


class DouyinSessionRequired(DouyinError):
    """The guest identity is missing, expired or refused."""


class DouyinCancelled(DouyinError):
    pass


@dataclass(frozen=True)
class DouyinSession:
    cookies: tuple[tuple[str, str, str], ...]  # (name, value, domain)
    user_agent: str
    created_at: float

    def cookie_map(self) -> dict[str, str]:
        return {name: value for name, value, _domain in self.cookies}

    def header_for(self, host: str) -> str:
        host = host.lower()
        parts = []
        for name, value, domain in self.cookies:
            scope = domain.lstrip(".").lower()
            if not scope or host == scope or host.endswith(f".{scope}"):
                parts.append(f"{name}={value}")
        return "; ".join(parts)


class DouyinSessionStore:
    """Holds the one guest identity in memory. Never written to disk."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._session: DouyinSession | None = None

    def set(self, cookies: list[Mapping[str, Any]], user_agent: str) -> DouyinSession:
        agent = str(user_agent or "").strip()
        if not re.search(r"Chrome/\d+", agent) or len(agent) > 400:
            raise DouyinError("Không đọc được thông tin trình duyệt của phiên Douyin.")
        kept: list[tuple[str, str, str]] = []
        for item in cookies or []:
            if not isinstance(item, Mapping):
                continue
            name = str(item.get("name") or "")
            value = str(item.get("value") or "")
            domain = str(item.get("domain") or "")
            scope = domain.lstrip(".").lower()
            if not name or not value or name.lower() in _ACCOUNT_COOKIES:
                continue
            if not any(scope == host or scope.endswith(f".{host}") for host in ALLOWED_PAGE_HOSTS):
                continue
            if any(ord(char) < 32 or char in ";\r\n" for char in name + value):
                continue
            kept.append((name, value, domain))
        session = DouyinSession(tuple(kept), agent, time.time())
        jar = session.cookie_map()
        if not websign.pick_uifid(jar) or not jar.get(websign.VERIFY_FP_COOKIE):
            raise DouyinSessionRequired("Phiên Douyin chưa đủ thông tin khách. Hãy tạo lại phiên.")
        with self._lock:
            self._session = session
        return session

    def get(self) -> DouyinSession:
        with self._lock:
            if self._session is None:
                raise DouyinSessionRequired("Cần tạo phiên Douyin trước khi tải.")
            return self._session

    def peek(self) -> DouyinSession | None:
        with self._lock:
            return self._session

    def clear(self) -> None:
        with self._lock:
            self._session = None


SESSIONS = DouyinSessionStore()


# --------------------------------------------------------------------------
# Network helpers
# --------------------------------------------------------------------------

def _is_page_host(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == base or host.endswith(f".{base}") for base in ALLOWED_PAGE_HOSTS)


def assert_public_host(host: str) -> None:
    """Refuse loopback, private and link-local targets, including after DNS."""
    name = host.strip("[]").lower().rstrip(".")
    if not name or name == "localhost" or name.endswith(".localhost") or name.endswith(".local"):
        raise DouyinError("Địa chỉ tải về không hợp lệ.")
    try:
        literal = ipaddress.ip_address(name)
        addresses = [literal]
    except ValueError:
        if "." not in name:
            raise DouyinError("Địa chỉ tải về không hợp lệ.") from None
        try:
            addresses = [ipaddress.ip_address(info[4][0]) for info in socket.getaddrinfo(name, 443, proto=socket.IPPROTO_TCP)]
        except (OSError, ValueError):
            raise DouyinError("Không kết nối được tới Douyin. Kiểm tra mạng rồi thử lại.") from None
    if not addresses or any(not address.is_global for address in addresses):
        raise DouyinError("Địa chỉ tải về không hợp lệ.")


def _new_http():
    from curl_cffi import requests as curl_requests

    try:
        return curl_requests.Session(impersonate=IMPERSONATE)
    except Exception:
        return curl_requests.Session(impersonate="chrome")


def _chrome_major(user_agent: str) -> str:
    match = re.search(r"Chrome/(\d+)", user_agent)
    return match.group(1) if match else "150"


def _platform_for(user_agent: str) -> dict[str, str]:
    if "Macintosh" in user_agent:
        return {"nav": "MacIntel", "hint": "macOS", "os_name": "Mac OS", "os_version": "10.15.7"}
    return {"nav": "Win32", "hint": "Windows", "os_name": "Windows", "os_version": "10"}


def browser_headers(session: DouyinSession, *, referer: str = HOME_URL) -> dict[str, str]:
    major = _chrome_major(session.user_agent)
    platform = _platform_for(session.user_agent)
    return {
        "User-Agent": session.user_agent,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": referer,
        "sec-ch-ua": f'"Chromium";v="{major}", "Not.A/Brand";v="24", "Google Chrome";v="{major}"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": f'"{platform["hint"]}"',
    }


def _check_cancel(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise DouyinCancelled("Đã huỷ tải video.")


def _get(
    http,
    url: str,
    *,
    session: DouyinSession | None,
    headers: Mapping[str, str],
    cancel: threading.Event | None = None,
    stream: bool = False,
    timeout: tuple[float, float] = (15, 40),
    follow: bool = True,
):
    """GET with every redirect hop validated before it is requested."""
    current = url
    for _hop in range(MAX_REDIRECTS + 1):
        _check_cancel(cancel)
        parsed = urlparse(current)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise DouyinError("Địa chỉ tải về không hợp lệ.")
        if parsed.username or parsed.password or parsed.port not in {None, 80, 443}:
            raise DouyinError("Địa chỉ tải về không hợp lệ.")
        assert_public_host(parsed.hostname)
        if parsed.scheme == "http":
            current = current.replace("http://", "https://", 1)
        hop_headers = dict(headers)
        if session is not None and _is_page_host(parsed.hostname):
            cookie = session.header_for(parsed.hostname)
            if cookie:
                hop_headers["Cookie"] = cookie
        response = None
        for attempt in range(2):
            try:
                response = http.get(current, headers=hop_headers, allow_redirects=False, stream=stream, timeout=timeout)
                break
            except Exception as exc:
                if isinstance(exc, DouyinError):
                    raise
                if attempt == 0:
                    # A dropped connection is common on the first request of a fresh TLS session.
                    if cancel is not None and cancel.wait(1.0):
                        raise DouyinCancelled("Đã huỷ tải video.") from exc
                    continue
                raise DouyinError("Không kết nối được tới Douyin. Kiểm tra mạng rồi thử lại.") from exc
        if follow and response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("location") or response.headers.get("Location") or ""
            close = getattr(response, "close", None)
            if callable(close):
                close()
            if not location:
                raise DouyinError("Douyin trả về chuyển hướng không hợp lệ.")
            current = urljoin(current, location)
            continue
        return response, current
    raise DouyinError("Douyin chuyển hướng quá nhiều lần.")


# --------------------------------------------------------------------------
# Links
# --------------------------------------------------------------------------

def _id_from_url(url: str) -> str | None:
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query))
    for key in ("modal_id", "aweme_id", "item_id"):
        match = re.fullmatch(_AWEME_ID, query.get(key, ""))
        if match:
            return match.group(1)
    match = re.search(rf"/(?:share/)?video/{_AWEME_ID}(?:/|$)", parsed.path)
    return match.group(1) if match else None


def _is_photo_note(url: str) -> bool:
    return bool(re.search(r"/(?:share/)?(?:note|slides)/[0-9]+", urlparse(url).path))


def resolve_aweme_id(url: str, *, http=None, cancel: threading.Event | None = None) -> str:
    """The numeric video id behind any Douyin link, following short links."""
    parsed = urlparse(url)
    if not parsed.hostname or not _is_page_host(parsed.hostname):
        raise DouyinError("Link này không phải của Douyin.")
    found = _id_from_url(url)
    if found:
        return found
    if _is_photo_note(url):
        raise DouyinError("Bài đăng này là ảnh, không có video để tải.")
    own = http is None
    http = http or _new_http()
    try:
        current = url
        for _hop in range(4):
            response, current = _get(
                http, current, session=None, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"},
                cancel=cancel, follow=False, timeout=(15, 20),
            )
            location = response.headers.get("location") or response.headers.get("Location") or ""
            if response.status_code not in {301, 302, 303, 307, 308} or not location:
                break
            current = urljoin(current, location)
            host = urlparse(current).hostname or ""
            if not _is_page_host(host):
                raise DouyinError("Link Douyin chuyển hướng tới nơi không được hỗ trợ.")
            found = _id_from_url(current)
            if found:
                return found
            if _is_photo_note(current):
                raise DouyinError("Bài đăng này là ảnh, không có video để tải.")
    finally:
        if own:
            close = getattr(http, "close", None)
            if callable(close):
                close()
    raise DouyinError("Không tìm thấy video trong link Douyin này. Hãy dán link trực tiếp tới một video.")


# --------------------------------------------------------------------------
# Signed detail request
# --------------------------------------------------------------------------

def _base_params(session: DouyinSession) -> dict[str, str]:
    version = re.search(r"Chrome/([0-9.]+)", session.user_agent)
    browser_version = version.group(1) if version else "150.0.0.0"
    platform = _platform_for(session.user_agent)
    return {
        "device_platform": "webapp",
        "aid": "6383",
        "channel": "channel_pc_web",
        "pc_client_type": "1",
        "version_code": "290100",
        "version_name": "29.1.0",
        "cookie_enabled": "true",
        "screen_width": "1920",
        "screen_height": "1080",
        "browser_language": "zh-CN",
        "browser_platform": platform["nav"],
        "browser_name": "Chrome",
        "browser_version": browser_version,
        "browser_online": "true",
        "engine_name": "Blink",
        "engine_version": browser_version,
        "os_name": platform["os_name"],
        "os_version": platform["os_version"],
        "cpu_core_num": "12",
        "device_memory": "8",
        "platform": "PC",
        "downlink": "10",
        "effective_type": "4g",
        "round_trip_time": "0",
        "update_version_code": "170400",
    }


def _ms_token(session: DouyinSession, rng: random.Random) -> str:
    token = session.cookie_map().get("msToken")
    if token:
        return token
    return "".join(rng.choice(_MS_TOKEN_ALPHABET) for _ in range(126)) + "=="


def signed_detail_request(
    aweme_id: str, session: DouyinSession, *, rng: random.Random | None = None, now: int | None = None,
) -> tuple[str, dict[str, str]]:
    """The full URL and headers for one aweme detail lookup."""
    source = rng or random.Random()
    jar = session.cookie_map()
    uifid = websign.pick_uifid(jar)
    verify_fp = jar.get(websign.VERIFY_FP_COOKIE)
    if not uifid or not verify_fp:
        raise DouyinSessionRequired("Phiên Douyin chưa đủ thông tin khách. Hãy tạo lại phiên.")
    params = {**_base_params(session), "aweme_id": str(aweme_id), "msToken": _ms_token(session, source)}
    query = urlencode(params)
    platform = _platform_for(session.user_agent)
    bogus = ABogus(
        session.user_agent, browser_info=browser_info_from_screen(1920, 1080, platform["nav"]), rng=source,
    ).get_value(query, body="", content_type="", **({"now_ms": now * 1000} if now is not None else {}))
    query = f"{query}&a_bogus={quote(bogus, safe='')}"
    pairs = [(unquote(name), unquote(value)) for name, _, value in (part.partition("=") for part in query.split("&") if part)]
    for name in websign.VERIFY_FP_PARAMS:
        pairs.append((name, verify_fp))
    signed_query, _signature, signature_headers = websign.sign(pairs, uifid, timestamp=now)
    headers = {
        **browser_headers(session),
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://www.douyin.com",
        **signature_headers,
    }
    return f"{DETAIL_URL}?{signed_query}", headers


def fetch_detail(aweme_id: str, session: DouyinSession, *, http=None, cancel: threading.Event | None = None) -> dict[str, Any]:
    """Call the detail endpoint; classify refusals as an expired session."""
    own = http is None
    http = http or _new_http()
    try:
        url, headers = signed_detail_request(aweme_id, session)
        response, _ = _get(http, url, session=session, headers=headers, cancel=cancel, follow=False)
        body = response.content if hasattr(response, "content") else b""
    finally:
        if own:
            close = getattr(http, "close", None)
            if callable(close):
                close()
    if response.status_code in {401, 403, 444} or not body:
        raise DouyinSessionRequired("Phiên Douyin đã hết hạn hoặc bị từ chối. Hãy tạo lại phiên.")
    if response.status_code == 429:
        raise DouyinError("Douyin đang giới hạn số lần truy cập. Hãy thử lại sau vài phút.")
    if response.status_code >= 400:
        raise DouyinError("Douyin không trả về dữ liệu video. Hãy thử lại sau.")
    try:
        payload = json.loads(body)
    except ValueError:
        raise DouyinSessionRequired("Douyin yêu cầu xác minh. Hãy tạo lại phiên.") from None
    if not isinstance(payload, dict):
        raise DouyinError("Douyin trả về dữ liệu không đọc được.")
    return payload


def verify_session(session: DouyinSession, *, http=None) -> bool:
    """True when Douyin accepts this identity's signatures.

    Asks for a video id that does not exist: an accepted request answers with a
    structured JSON body (a "not found" status), a refused one with 403 or an
    empty or non-JSON body.
    """
    try:
        payload = fetch_detail("0", session, http=http)
    except DouyinSessionRequired:
        return False
    return isinstance(payload.get("status_code"), int)


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------

def _http_urls(value: Any) -> list[str]:
    urls: list[str] = []
    if isinstance(value, str):
        if value.startswith(("http://", "https://")):
            urls.append(value)
    elif isinstance(value, list):
        for item in value:
            urls.extend(_http_urls(item))
    elif isinstance(value, dict):
        for key in ("url_list", "urlList", "url"):
            urls.extend(_http_urls(value.get(key)))
    return list(dict.fromkeys(urls))


def _number(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


# Douyin also offers an enlarged copy of a video (a 1080p recording sent again at twice the size): the same picture in
# four times the pixels, no sharper, and slower to open and to jump around in. The editor works from the real size.
MAX_VIDEO_SIDE = 1080


def extract_download_urls(aweme: Mapping[str, Any]) -> list[str]:
    """Playable video URLs: sizes up to 1080 first, then H.264, then by resolution and size."""
    video = aweme.get("video") if isinstance(aweme.get("video"), Mapping) else {}
    candidates: list[str] = []

    def add(value: Any) -> None:
        for url in _http_urls(value):
            if url not in candidates:
                candidates.append(url)

    rates = video.get("bit_rate")
    if isinstance(rates, list):
        def score(rate: Mapping[str, Any]) -> tuple[int, int, int, int, int]:
            play = rate.get("play_addr") if isinstance(rate.get("play_addr"), Mapping) else {}
            width, height = _number(play.get("width")), _number(play.get("height"))
            return (
                1 if not width or not height or min(width, height) <= MAX_VIDEO_SIDE else 0,
                0 if _number(rate.get("is_h265")) or _number(rate.get("is_bytevc1")) else 1,
                min(width, height) if width and height else 0,
                _number(play.get("data_size")),
                _number(rate.get("bit_rate")),
            )

        for rate in sorted((item for item in rates if isinstance(item, Mapping)), key=score, reverse=True):
            add(rate.get("play_addr"))
    for key in ("play_addr_h264", "play_addr", "play_api", "download_addr"):
        add(video.get(key))
    return candidates


@dataclass(frozen=True)
class DouyinVideo:
    aweme_id: str
    title: str
    uploader: str
    duration: float | None
    thumbnail: str
    urls: tuple[str, ...]


def parse_detail(payload: Mapping[str, Any], aweme_id: str) -> DouyinVideo:
    detail = payload.get("aweme_detail")
    if not isinstance(detail, Mapping):
        reason = payload.get("filter_detail") if isinstance(payload.get("filter_detail"), Mapping) else {}
        notice = str(reason.get("notice") or reason.get("detail_msg") or "")
        if reason or _number(payload.get("status_code")) not in {0}:
            raise DouyinError(f"Video này không còn khả dụng hoặc đã bị ẩn.{(' ' + notice) if notice else ''}".strip())
        raise DouyinError("Douyin không trả về dữ liệu cho video này.")
    video = detail.get("video") if isinstance(detail.get("video"), Mapping) else {}
    duration_ms = _number(detail.get("duration")) or _number(video.get("duration"))
    images = detail.get("images")
    urls = extract_download_urls(detail)
    if (isinstance(images, list) and images and duration_ms <= 0) or not urls:
        raise DouyinError("Bài đăng này là ảnh hoặc không có video để tải.")
    description = re.sub(r"\s+", " ", str(detail.get("desc") or "")).strip()
    author = detail.get("author") if isinstance(detail.get("author"), Mapping) else {}
    cover = next(iter(_http_urls(video.get("cover") or video.get("origin_cover"))), "")
    return DouyinVideo(
        aweme_id=str(aweme_id),
        title=(description or f"Douyin {aweme_id}")[:200],
        uploader=str(author.get("nickname") or "")[:120],
        duration=duration_ms / 1000 if duration_ms > 0 else None,
        thumbnail=cover if cover.startswith("https://") else cover.replace("http://", "https://", 1) if cover else "",
        urls=tuple(urls),
    )


# --------------------------------------------------------------------------
# Public operations
# --------------------------------------------------------------------------

def inspect(url: str, *, cancel: threading.Event | None = None, http=None) -> dict[str, Any]:
    session = SESSIONS.get()
    own = http is None
    http = http or _new_http()
    try:
        aweme_id = resolve_aweme_id(url, http=http, cancel=cancel)
        try:
            video = parse_detail(fetch_detail(aweme_id, session, http=http, cancel=cancel), aweme_id)
        except DouyinSessionRequired:
            SESSIONS.clear()
            raise
    finally:
        if own:
            close = getattr(http, "close", None)
            if callable(close):
                close()
    return {
        "url": f"https://www.douyin.com/video/{aweme_id}",
        "source": "Douyin",
        "title": video.title,
        "uploader": video.uploader,
        "duration": video.duration,
        "thumbnail": video.thumbnail,
        "is_live": False,
    }


def _safe_name(text: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:80].strip(" .") or "Douyin"


def download(
    url: str,
    directory: Path,
    progress: Callable[[dict[str, Any]], None] | None = None,
    cancel: threading.Event | None = None,
    *,
    validate: Callable[[Path], bool],
    http=None,
) -> dict[str, Any]:
    """Download one video into ``directory``; return its file details."""
    session = SESSIONS.get()
    own = http is None
    http = http or _new_http()
    try:
        aweme_id = resolve_aweme_id(url, http=http, cancel=cancel)
        try:
            video = parse_detail(fetch_detail(aweme_id, session, http=http, cancel=cancel), aweme_id)
        except DouyinSessionRequired:
            SESSIONS.clear()
            raise
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"{_safe_name(video.title)} [{aweme_id}].mp4"
        partial = target.with_name(target.name + ".part")
        last_error: BaseException | None = None
        for index, media_url in enumerate(video.urls[:6]):
            _check_cancel(cancel)
            try:
                written = _stream_to_file(http, media_url, partial, session, video.aweme_id, progress, cancel)
                has_audio = validate(partial)
                partial.replace(target)
                return {
                    "path": str(target), "name": target.name, "bytes": written, "title": video.title,
                    "has_audio": has_audio, "source": "Douyin",
                }
            except DouyinCancelled:
                partial.unlink(missing_ok=True)
                raise
            except Exception as exc:
                last_error = exc
                partial.unlink(missing_ok=True)
                logger.info("Douyin media candidate %d failed: %s", index + 1, str(exc)[:200])
        if isinstance(last_error, DouyinError):
            raise last_error
        raise DouyinError("Không tải được file video từ Douyin. Hãy thử lại sau.")
    finally:
        if own:
            close = getattr(http, "close", None)
            if callable(close):
                close()


def _stream_to_file(
    http, media_url: str, partial: Path, session: DouyinSession, aweme_id: str,
    progress: Callable[[dict[str, Any]], None] | None, cancel: threading.Event | None,
) -> int:
    headers = {
        **browser_headers(session, referer=f"https://www.douyin.com/video/{aweme_id}"),
        "Accept": "*/*",
        "Accept-Encoding": "identity",
    }
    response, _final = _get(http, media_url, session=session, headers=headers, cancel=cancel, stream=True, timeout=(15, 60))
    try:
        if response.status_code >= 400:
            raise DouyinError(f"Máy chủ video trả về lỗi {response.status_code}.")
        content_type = str(response.headers.get("content-type") or "").lower()
        if "text/html" in content_type or "json" in content_type:
            raise DouyinError("Máy chủ không trả về file video.")
        total = _number(response.headers.get("content-length"))
        if total > MAX_FILE_BYTES:
            raise DouyinError("Video quá lớn để tải (tối đa 4 GB).")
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
                    raise DouyinError("Video quá lớn để tải (tối đa 4 GB).")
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
            raise DouyinError("File tải về quá nhỏ.")
        if progress is not None:
            progress({"status": "processing", "progress": 98.0})
        return written
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()
