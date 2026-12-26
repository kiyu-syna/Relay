"""What every comment adapter shares.

Safety rules every adapter keeps:

* it only ever opens pages of its own platform (``normalize_post_url`` refuses any other host);
* it stops at a sign-in page, a CAPTCHA or an account check and raises ``CommentBlocked``: Relay never solves or
  bypasses one;
* it calls ``on_submit`` right before the click that sends. From that moment a failure is "uncertain", because the
  comment may exist; Relay never sends an uncertain comment a second time on its own;
* it reports success only when the platform confirmed it (its answer to the request that created the comment, or
  the new comment visible on the page).
"""
from __future__ import annotations

import asyncio
import contextvars
import inspect
import json
import random
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit, urlunsplit

from profile_automation.async_browser_utils import is_captcha_present

ALLOWED_HOSTS = {
    "tiktok": ("tiktok.com",),
    "youtube": ("youtube.com", "youtu.be"),
    "facebook": ("facebook.com", "fb.watch"),
    "instagram": ("instagram.com",),
    "x": ("x.com", "twitter.com"),
    "threads": ("threads.com", "threads.net"),
}


@dataclass
class Post:
    url: str
    id: str = ""
    text: str = ""
    author: str = ""
    created_at: int = 0  # unix seconds, 0 when unknown
    comments: int = -1  # the comment count the platform shows, -1 when unknown

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Comment:
    id: str
    post_url: str
    text: str
    author: str = ""  # display name
    author_id: str = ""  # handle or id, used to skip the account's own comments
    created_at: int = 0
    is_reply: bool = False
    parent_id: str = ""
    mine: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SendOutcome:
    status: str  # "ok" | "uncertain" | "failed"
    comment_id: str = ""
    url: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


@dataclass
class OwnAccount:
    profile_url: str
    handle: str = ""
    name: str = ""


class CommentBlocked(RuntimeError):
    """The platform needs a person: signed out, CAPTCHA, account check, or the account is restricted.

    ``kind``: "login", "captcha", "verification" or "restricted".
    """

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class CommentUnavailable(RuntimeError):
    """This post cannot take the action: comments turned off, post removed, target comment gone."""


class NotSupported(RuntimeError):
    """The adapter does not offer this way of finding posts."""


SubmitHook = Callable[[], Any]


def normalize_post_url(platform: str, url: str) -> str:
    """An https URL on the platform's own domain, without fragment; anything else raises ``ValueError``."""
    raw = str(url or "").strip()
    if not raw:
        raise ValueError("Thiếu link bài đăng.")
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    allowed = ALLOWED_HOSTS.get(platform, ())
    if parts.scheme not in {"https", "http"} or not any(host == d or host.endswith("." + d) for d in allowed):
        raise ValueError(f"Link không thuộc {platform}: {url}")
    if parts.username or parts.password or parts.port:
        raise ValueError("Link bài đăng không hợp lệ.")
    return urlunsplit(("https", host, parts.path or "/", parts.query, ""))


def host_is(url: str, platform: str) -> bool:
    try:
        normalize_post_url(platform, url)
        return True
    except ValueError:
        return False


async def pause(low: float, high: float) -> None:
    """A human-length wait between ``low`` and ``high`` seconds, skewed to the short end."""
    low = max(0.0, float(low))
    high = max(low, float(high))
    await asyncio.sleep(random.triangular(low, high, low + (high - low) * 0.35))


async def first_visible(page, selectors: Iterable[str], timeout: float = 8.0, *, within=None):
    """The first visible element among ``selectors`` (polled), or None."""
    root = within or page
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(0.2, timeout)
    selectors = tuple(selectors)
    while True:
        for selector in selectors:
            try:
                matches = root.locator(selector)
                count = min(await matches.count(), 6)
                for index in range(count):
                    candidate = matches.nth(index)
                    if await candidate.is_visible():
                        return candidate
            except Exception:
                continue
        if loop.time() >= deadline:
            return None
        await asyncio.sleep(0.3)


def flatten(text: str) -> str:
    """Comments go out on one line: on most platforms Enter sends."""
    return re.sub(r"\s*\n+\s*", " ", str(text or "")).strip()


async def click_like_person(page, locator) -> None:
    """A mouse click at a point inside the element, like a hand would.

    Editors such as TikTok's (Draft.js) lay their "Add a comment…" placeholder over the real box: Playwright's
    element click refuses because the placeholder "intercepts pointer events", while a real click on that spot
    goes through to the box. So the click is made with the mouse at the element's position.
    """
    await locator.scroll_into_view_if_needed(timeout=5000)
    box = await locator.bounding_box()
    if not box or box["width"] < 2 or box["height"] < 2:
        await locator.click(timeout=6000)
        return
    x = box["x"] + box["width"] * random.uniform(0.25, 0.6)
    y = box["y"] + box["height"] * random.uniform(0.35, 0.65)
    await page.mouse.move(x - random.uniform(30, 90), y + random.uniform(-25, 25), steps=random.randint(4, 9))
    await page.mouse.move(x, y, steps=random.randint(3, 6))
    await pause(0.05, 0.2)
    await page.mouse.click(x, y)


async def has_focus(locator) -> bool:
    try:
        return bool(await locator.evaluate("e => e === document.activeElement || e.contains(document.activeElement)"))
    except Exception:
        return False


async def type_like_person(page, locator, text: str) -> None:
    """Click into the box and type the text with human key timing (no paste, no ``fill``)."""
    await pause(0.25, 0.7)
    await click_like_person(page, locator)
    await pause(0.3, 0.8)
    if not await has_focus(locator):
        await locator.focus()
        await pause(0.2, 0.4)
    if not await has_focus(locator):
        raise CommentUnavailable("Không đặt được con trỏ vào ô bình luận.")
    # A reply box can start with "@name " filled in, and the click may have put the caret inside it.
    await page.keyboard.press("End")
    for index, chunk in enumerate(re.findall(r"\S+\s*|\s+", flatten(text))):
        await page.keyboard.type(chunk, delay=random.randint(35, 95))
        if index and random.random() < 0.12:
            await pause(0.2, 0.7)  # a short think between words, now and then
    await pause(0.4, 1.0)


async def editor_text(locator) -> str:
    try:
        return str(await locator.evaluate("e => e.value !== undefined ? e.value : e.innerText") or "")
    except Exception:
        return ""


async def fire(hook: SubmitHook | None) -> None:
    if hook is None:
        return
    result = hook()
    if inspect.isawaitable(result):
        await result


class ResponseWatch:
    """Collects the JSON answers of requests whose URL contains one of ``hints`` (optionally only after ``arm``)."""

    def __init__(self, page, hints: Iterable[str], *, method: str = "", armed: bool = True, limit: int = 40):
        self.page = page
        self.hints = tuple(hints)
        self.method = method.upper()
        self.armed = armed
        self.limit = limit
        self.items: list[dict] = []
        self._handler = self._on_response
        page.on("response", self._handler)

    def arm(self) -> None:
        self.armed = True
        self.items.clear()

    async def _on_response(self, response) -> None:
        if not self.armed or len(self.items) >= self.limit:
            return
        url = str(getattr(response, "url", "") or "")
        if not any(hint in url for hint in self.hints):
            return
        try:
            if self.method and str(response.request.method).upper() != self.method:
                return
            text = await response.text()
        except Exception:
            return
        payload: Any = None
        for candidate in (text, text.split("\n", 1)[0] if "\n" in text else ""):
            if not candidate:
                continue
            try:
                payload = json.loads(re.sub(r"^for \(;;\);", "", candidate))
                break
            except ValueError:
                continue
        try:
            sent = str(response.request.post_data or "")[:20_000]
        except Exception:
            sent = ""
        self.items.append({"url": url, "status": int(getattr(response, "status", 0) or 0), "json": payload, "text": text[:200_000], "sent": sent})

    async def wait(self, predicate: Callable[[dict], bool], timeout: float) -> dict | None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        seen = 0
        while True:
            for item in self.items[seen:]:
                if predicate(item):
                    return item
            seen = len(self.items)
            if loop.time() >= deadline:
                return None
            await asyncio.sleep(0.25)

    def close(self) -> None:
        if self._handler is not None:
            try:
                self.page.remove_listener("response", self._handler)
            except Exception:
                pass
            self._handler = None


CaptchaWaiter = Callable[[Any], Any]
# Set by whoever runs the operation: ``await waiter(page)`` shows the window, tells the person and returns whether
# they solved it in time. Relay itself never touches a CAPTCHA.
captcha_waiter: contextvars.ContextVar[CaptchaWaiter | None] = contextvars.ContextVar("captcha_waiter", default=None)


async def check_captcha(page) -> None:
    if not await is_captcha_present(page):
        return
    waiter = captcha_waiter.get()
    if waiter is not None:
        try:
            if await waiter(page):
                return
        except CommentBlocked:
            raise
        except Exception:  # noqa: BLE001 - a broken waiter must not hide the CAPTCHA
            pass
    raise CommentBlocked("captcha", "Nền tảng đang hiện CAPTCHA; hãy mở hồ sơ và tự xử lý, Relay không vượt CAPTCHA.")


async def wait_until_solved(page, seconds: float, *, poll: float = 3.0) -> bool:
    """Wait for a person to clear the CAPTCHA on ``page``: True once it has been gone for two checks in a row."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    clear = 0
    while loop.time() < deadline:
        await asyncio.sleep(poll)
        try:
            clear = clear + 1 if not await is_captcha_present(page) else 0
        except Exception:  # noqa: BLE001 - the page navigating away mid-check
            clear = 0
        if clear >= 2:
            return True
    return False


async def window_state(page) -> tuple[Any, int, str]:
    """(CDP session, window id, state) of the browser window that shows ``page``; (None, 0, "") when unknown."""
    try:
        session = await page.context.new_cdp_session(page)
        found = await session.send("Browser.getWindowForTarget")
        return session, int(found["windowId"]), str((found.get("bounds") or {}).get("windowState") or "normal")
    except Exception:  # noqa: BLE001 - not every browser offers this
        return None, 0, ""


async def set_window_state(session, window_id: int, state: str) -> None:
    if session is None or not window_id or not state:
        return
    try:
        await session.send("Browser.setWindowBounds", {"windowId": window_id, "bounds": {"windowState": state}})
    except Exception:  # noqa: BLE001 - showing the window is a courtesy
        pass


async def goto(page, url: str, *, wait: float = 2.5, timeout_ms: int = 45_000) -> None:
    await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    await pause(wait, wait + 1.5)


class CommentAdapter:
    platform = ""
    label = ""

    async def own_account(self, page) -> OwnAccount:
        raise NotImplementedError

    async def list_posts(self, page, profile_url: str, limit: int = 10) -> list[Post]:
        raise NotImplementedError

    async def search_posts(self, page, keyword: str, limit: int = 10) -> list[Post]:
        raise NotSupported(f"{self.label} chưa hỗ trợ tìm bài theo từ khóa.")

    async def read_comments(self, page, post_url: str, limit: int = 30, own_handle: str = "") -> list[Comment]:
        raise NotImplementedError

    async def read_all_comments(self, page, own_handle: str, limit: int = 200) -> list[tuple[Post, Comment]]:
        """Recent comments on all of the account's own posts from one page, newest first, when the platform has one."""
        raise NotSupported(f"{self.label} không có trang gom bình luận.")

    async def describe_post(self, page, post_url: str) -> str:
        """What the post says, from the page's share tags (og:description, then the title)."""
        await goto(page, normalize_post_url(self.platform, post_url), wait=2)
        return await self._share_text(page)

    async def post_text(self, page) -> str:
        """The words of the post open in ``page``, from its own markup; "" when the platform has no known place."""
        return ""

    async def open_post_text(self, page) -> str:
        """What the post open in ``page`` says, without loading anything: right after ``read_comments``."""
        text = await self.post_text(page) or await self._share_text(page)
        return re.sub(r"\s+", " ", str(text or "")).strip()[:600]

    @staticmethod
    async def _share_text(page) -> str:
        try:
            text = await page.evaluate(
                """() => {
                  const meta = n => (document.querySelector(`meta[property="${n}"], meta[name="${n}"]`) || {}).content || '';
                  return meta('og:description') || meta('description') || meta('og:title') || document.title || '';
                }"""
            )
        except Exception:
            return ""
        return re.sub(r"\s+", " ", str(text or "")).strip()[:600]

    async def send(
        self,
        page,
        post_url: str,
        text: str,
        *,
        reply_to: Comment | None = None,
        on_submit: SubmitHook | None = None,
    ) -> SendOutcome:
        raise NotImplementedError


def same_text(a: str, b: str) -> bool:
    """Loose equality for "is our comment on the page now": spaces and case do not matter."""
    squash = lambda value: re.sub(r"\s+", " ", str(value or "")).strip().casefold()  # noqa: E731
    left, right = squash(a), squash(b)
    return bool(left and right) and (left == right or left in right or right in left)


def json_walk(value: Any):
    """Every dict inside ``value``, depth first."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            yield item
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)


_RELATIVE_UNITS = (
    (("giây", "second", "sec", "秒"), 1),
    (("phút", "minute", "min", "分钟"), 60),
    (("giờ", "tiếng", "hour", "hr", "小时"), 3600),
    (("ngày", "day", "天"), 86400),
    (("tuần", "week", "wk", "周"), 7 * 86400),
    (("tháng", "month", "月"), 30 * 86400),
    (("năm", "year", "yr", "年"), 365 * 86400),
)


def relative_to_unix(text: str, now: float | None = None) -> int:
    """Unix seconds for "3 ngày trước", "2 hours ago", "5w", "vừa xong" and the like; 0 when unreadable."""
    import time as _time

    value = str(text or "").strip().casefold()
    if not value:
        return 0
    current = now if now is not None else _time.time()
    if any(word in value for word in ("vừa xong", "just now", "now", "刚刚")):
        return int(current)
    match = re.search(r"(\d+)\s*([^\d\s(]+)", value)
    if not match:
        return 0
    amount, unit = int(match.group(1)), match.group(2)
    for words, seconds in _RELATIVE_UNITS:
        if any(unit.startswith(word) for word in words):
            return int(current - amount * seconds)
    short = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 7 * 86400, "y": 365 * 86400}
    if unit in short:
        return int(current - amount * short[unit])
    return 0


def int_or_zero(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


__all__ = [
    "ALLOWED_HOSTS",
    "Comment",
    "CommentAdapter",
    "CommentBlocked",
    "CommentUnavailable",
    "NotSupported",
    "OwnAccount",
    "Post",
    "ResponseWatch",
    "SendOutcome",
    "captcha_waiter",
    "check_captcha",
    "set_window_state",
    "wait_until_solved",
    "window_state",
    "editor_text",
    "field",
    "fire",
    "first_visible",
    "flatten",
    "goto",
    "host_is",
    "int_or_zero",
    "json_walk",
    "normalize_post_url",
    "pause",
    "same_text",
    "type_like_person",
]
