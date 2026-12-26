"""TikTok comments through the web app (tiktok.com), as checked on the live site in December 2026.

Reading uses the answers the page itself fetches (``/api/comment/list/``, ``/api/post/item_list/``): they carry ids
and handles the page does not show. Sending types into the comment box and waits for the answer to
``/api/comment/publish/``, which holds the new comment's id.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, quote, urlsplit

from core.utils import logger

from profile_automation.commenters.base import (
    Comment,
    CommentAdapter,
    CommentBlocked,
    CommentUnavailable,
    NotSupported,
    OwnAccount,
    Post,
    ResponseWatch,
    SendOutcome,
    SubmitHook,
    check_captcha,
    click_like_person,
    editor_text,
    fire,
    first_visible,
    goto,
    int_or_zero,
    normalize_post_url,
    pause,
    same_text,
    type_like_person,
)

BASE = "https://www.tiktok.com"
STUDIO_COMMENTS = f"{BASE}/tiktokstudio/comment"
STUDIO_API = "/tiktokstudio/api/web/commentsV2"
STUDIO_PAGES = 5  # pages of comments scrolled in at most (TikTok sends about 20 a page)
COMMENT_ICON = ('[data-e2e="comment-icon"]', '[data-e2e="browse-comment-icon"]')
COMMENT_BOX = ('[data-e2e="comment-text"] [contenteditable="true"]', '[data-e2e="comment-text"]', '[data-e2e="comment-input"] [contenteditable="true"]')
COMMENT_POST = ('[data-e2e="comment-post"]',)
REPLY_BOX = ('[data-e2e="comment-reply-text"] [contenteditable="true"]', '[data-e2e="comment-reply-input"] [contenteditable="true"]')
REPLY_POST = ('[data-e2e="comment-reply-post"]',)
REPLY_BUTTON = '[data-e2e="comment-reply-1"], [data-e2e="comment-reply-2"]'
REPLY_BUTTON_XPATH = "@data-e2e='comment-reply-1' or @data-e2e='comment-reply-2'"
VIDEO_TEXT = '[data-e2e="browse-video-desc"], [data-e2e="video-desc"]'
VIDEO_ID = re.compile(r"/(?:video|photo)/(\d{8,})")


def video_id(url: str) -> str:
    match = VIDEO_ID.search(str(url or ""))
    return match.group(1) if match else ""


def _login_page(url: str) -> bool:
    lowered = str(url or "").lower()
    return "/login" in lowered or "passport.tiktok" in lowered


def parse_comment_list(payload: dict, post_url: str, own_handle: str = "") -> list[Comment]:
    rows: list[Comment] = []
    for item in (payload or {}).get("comments") or []:
        if not isinstance(item, dict):
            continue
        user = item.get("user") or {}
        handle = str(user.get("unique_id") or "")
        cid = str(item.get("cid") or "")
        text = str(item.get("text") or item.get("share_info", {}).get("desc") or "").strip()
        if not cid or not text:
            continue
        reply_to = str(item.get("reply_id") or "")
        rows.append(
            Comment(
                id=cid,
                post_url=post_url,
                text=text,
                author=str(user.get("nickname") or handle),
                author_id=handle,
                created_at=int_or_zero(item.get("create_time")),
                is_reply=bool(reply_to and reply_to != "0"),
                parent_id=reply_to if reply_to != "0" else "",
                mine=bool(own_handle) and handle.casefold() == own_handle.casefold(),
            )
        )
    return rows


def parse_item_list(payload: dict) -> list[Post]:
    posts: list[Post] = []
    for item in (payload or {}).get("itemList") or (payload or {}).get("item_list") or []:
        if not isinstance(item, dict):
            continue
        vid = str(item.get("id") or "")
        author = (item.get("author") or {}).get("uniqueId") or ""
        if not vid or not author:
            continue
        posts.append(
            Post(
                url=f"{BASE}/@{author}/video/{vid}",
                id=vid,
                text=str(item.get("desc") or ""),
                author=str(author),
                created_at=int_or_zero(item.get("createTime")),
                comments=_comment_count(item),
            )
        )
    return posts


def parse_studio_comments(payload: dict, own_handle: str = "") -> list[tuple[Post, Comment]]:
    """Rows of TikTok Studio's "all comments" answer (``/tiktokstudio/api/web/commentsV2``): (video, comment)."""
    rows: list[tuple[Post, Comment]] = []
    for item in (payload or {}).get("comments") or []:
        if not isinstance(item, dict):
            continue
        user = item.get("user") or {}
        video = item.get("item") or {}
        handle = str(user.get("uniqueId") or "")
        cid = str(item.get("commentId") or "")
        vid = str(video.get("itemId") or "")
        text = str(item.get("text") or "").strip()
        if not cid or not vid or not text or not own_handle:
            continue
        url = f"{BASE}/@{own_handle}/video/{vid}"
        reply_to = str(item.get("replyToCommentId") or item.get("parentCommentId") or "")
        post = Post(
            url=url,
            id=vid,
            text=str(video.get("desc") or ""),
            author=own_handle,
            created_at=int_or_zero(video.get("createTime") or video.get("postTime")),
            comments=int_or_zero(video.get("commentCount")) if str(video.get("commentCount", "")).isdigit() else -1,
        )
        comment = Comment(
            id=cid,
            post_url=url,
            text=text,
            author=str(user.get("nickname") or handle),
            author_id=handle,
            created_at=int_or_zero(item.get("createTime")),
            is_reply=bool(reply_to and reply_to != "0"),
            parent_id=reply_to if reply_to != "0" else "",
            mine=handle.casefold() == own_handle.casefold(),
        )
        rows.append((post, comment))
    return rows


async def _written_by(box, handle: str, nickname: str) -> bool:
    """Whether the comment block ``box`` is by ``handle``. The page shows the nickname; the handle is only in the
    profile link (seen live: "Tại sao vậy?" over a link to ``/@kiyora_dyna``)."""
    if not handle:
        return True
    hrefs = await box.evaluate("e => [...e.querySelectorAll('a[href]')].map(a => a.getAttribute('href') || '')")
    names = {href.split("?")[0].rstrip("/").rsplit("/@", 1)[-1].casefold() for href in hrefs if "/@" in href}
    if names:
        return handle in names
    text = (await box.inner_text()).casefold()  # no link at all: fall back on what is written
    return handle in text or bool(nickname and nickname.casefold() in text)


def _answer_for(item: dict, vid: str) -> bool:
    """Whether a captured ``/api/comment/list`` answer belongs to video ``vid``."""
    if not vid:
        return True
    asked = parse_qs(urlsplit(str(item.get("url") or "")).query).get("aweme_id") or [""]
    if asked[0]:
        return asked[0] == vid
    rows = (item.get("json") or {}).get("comments") or []
    return all(str((row or {}).get("aweme_id") or vid) == vid for row in rows if isinstance(row, dict))


def _comment_count(item: dict) -> int:
    for stats in (item.get("statsV2"), item.get("stats")):
        if isinstance(stats, dict) and str(stats.get("commentCount", "")).strip().isdigit():
            return int(stats["commentCount"])
    return -1


class TikTokCommenter(CommentAdapter):
    platform = "tiktok"
    label = "TikTok"

    async def _check(self, page) -> None:
        if _login_page(page.url):
            raise CommentBlocked("login", "TikTok đã hết phiên đăng nhập; hãy mở hồ sơ và đăng nhập lại.")
        await check_captcha(page)

    async def own_account(self, page) -> OwnAccount:
        await goto(page, f"{BASE}/profile", wait=3)
        await self._check(page)
        match = re.search(r"tiktok\.com/@([^/?#]+)", page.url)
        if not match:
            raise CommentBlocked("login", "Không xác định được tài khoản TikTok đang đăng nhập.")
        handle = match.group(1)
        return OwnAccount(profile_url=f"{BASE}/@{handle}", handle=handle, name=handle)

    async def list_posts(self, page, profile_url: str, limit: int = 10) -> list[Post]:
        url = normalize_post_url(self.platform, profile_url)
        watch = ResponseWatch(page, ("/api/post/item_list",))
        try:
            await goto(page, url, wait=3)
            await self._check(page)
            answer = await watch.wait(lambda item: isinstance(item["json"], dict), 12)
            posts = parse_item_list(answer["json"]) if answer else []
            if not posts:
                links = await page.evaluate(
                    "() => [...new Set([...document.querySelectorAll('a[href*=\"/video/\"]')].map(a => a.href.split('?')[0]))]"
                )
                posts = [Post(url=link, id=video_id(link)) for link in links if video_id(link)]
            return posts[:limit]
        finally:
            watch.close()

    async def search_posts(self, page, keyword: str, limit: int = 10) -> list[Post]:
        watch = ResponseWatch(page, ("/api/search/",))
        try:
            await goto(page, f"{BASE}/search/video?q={quote(keyword)}", wait=4)
            await self._check(page)
            answer = await watch.wait(lambda item: isinstance(item["json"], dict) and bool(item["json"].get("item_list") or item["json"].get("data")), 12)
            posts: list[Post] = []
            if answer:
                payload = answer["json"]
                items = payload.get("item_list") or [row.get("item") for row in payload.get("data") or [] if isinstance(row, dict)]
                posts = parse_item_list({"itemList": [item for item in items if isinstance(item, dict)]})
            if not posts:
                links = await page.evaluate(
                    "() => [...new Set([...document.querySelectorAll('a[href*=\"/video/\"]')].map(a => a.href.split('?')[0]))]"
                )
                posts = [Post(url=link, id=video_id(link)) for link in links if video_id(link)]
            return posts[:limit]
        finally:
            watch.close()

    async def _open_video(self, page, post_url: str) -> None:
        """Open the video the way a person does: from its author's page, by clicking its tile.

        TikTok's firewall often answers a direct load of a ``/video/`` URL with 403 (seen live: every time after
        another site was open in the tab), while the profile page loads and the click opens the video in place.
        """
        url = normalize_post_url(self.platform, post_url)
        vid = video_id(url)
        if not vid:
            raise CommentUnavailable("Link TikTok không phải link video.")
        if video_id(page.url) == vid and await first_visible(page, COMMENT_ICON + COMMENT_BOX, timeout=1):
            await self._open_comments(page)
            return
        author = re.search(r"tiktok\.com/(@[^/?#]+)", url)
        if author and await self._click_tile(page, f"{BASE}/{author.group(1)}", vid):
            await self._open_comments(page)
            return
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
            status = response.status if response else 200
        except Exception as exc:  # noqa: BLE001 - net::ERR_HTTP_RESPONSE_CODE_FAILURE is the 403 above
            status = 403 if "ERR_HTTP_RESPONSE_CODE_FAILURE" in str(exc) else 0
            if not status:
                raise
        await pause(2.5, 4)
        await self._check(page)
        if status >= 400 or not video_id(page.url):
            raise CommentUnavailable(
                "TikTok không cho mở video này (HTTP %s) và không thấy nó trên trang của tác giả; có thể video đã bị "
                "xóa hoặc ở chế độ riêng tư." % status
            )
        await self._open_comments(page)

    async def _click_tile(self, page, profile_url: str, vid: str) -> bool:
        """Open the video from its tile in the author's post grid; False when that does not work.

        Only a visible tile of the grid counts: the page also holds a hidden inbox whose notifications link to the
        same videos (seen live: picking that link waited on an invisible element and failed the whole run).
        """
        await goto(page, profile_url, wait=3)
        await self._check(page)
        tiles = page.locator(f'[data-e2e="user-post-item"] a[href*="/video/{vid}"], [data-e2e="user-post-item-list"] a[href*="/video/{vid}"]')
        tile = None
        for _ in range(8):
            for index in range(await tiles.count()):
                candidate = tiles.nth(index)
                if await candidate.is_visible():
                    tile = candidate
                    break
            if tile is not None:
                break
            await page.mouse.wheel(0, 1400)
            await pause(1.0, 1.8)
        if tile is None:
            return False
        try:
            await tile.scroll_into_view_if_needed(timeout=5000)
            await pause(0.4, 1.0)
            await click_like_person(page, tile)
        except Exception as exc:  # noqa: BLE001 - the caller then loads the video directly
            logger.info("[Bình luận] TikTok: không bấm được ô video %s: %s", vid, exc)
            return False
        for _ in range(20):
            if video_id(page.url) == vid:
                break
            await pause(0.3, 0.5)
        await pause(1.5, 2.5)
        await self._check(page)
        return video_id(page.url) == vid

    async def _open_comments(self, page) -> None:
        box = await first_visible(page, COMMENT_BOX, timeout=2)
        if box is not None:
            return
        icon = await first_visible(page, COMMENT_ICON, timeout=8)
        if icon is None:
            raise CommentUnavailable("Không thấy nút bình luận của video TikTok này.")
        await icon.click(timeout=6000)
        await pause(1.5, 2.5)

    async def open_post_text(self, page) -> str:
        """The caption shown with the open video. The share tags are not used: a video opened from its author's page
        keeps that page's tags, so they would describe the account instead of the video."""
        try:
            text = await page.evaluate(
                "(selector) => { const all = [...document.querySelectorAll(selector)].filter(e => e.getClientRects().length);"
                " return all.length ? all[0].innerText : ''; }",
                VIDEO_TEXT,
            )
        except Exception:  # noqa: BLE001 - the comments alone still tell what the video is about
            return ""
        return re.sub(r"\s+", " ", str(text or "")).strip()[:600]

    async def read_comments(self, page, post_url: str, limit: int = 30, own_handle: str = "") -> list[Comment]:
        watch = ResponseWatch(page, ("/api/comment/list",))
        try:
            await self._open_video(page, post_url)
            vid = video_id(post_url)
            await watch.wait(lambda item: isinstance(item["json"], dict) and _answer_for(item, vid), 10)
            comments: list[Comment] = []
            seen: set[str] = set()
            # The page also answers for videos opened before this one (seen live: a list of the previous video
            # arrived while this one opened); taking those would reply under the wrong video.
            for item in [item for item in watch.items if _answer_for(item, vid)]:
                for comment in parse_comment_list(item["json"] or {}, normalize_post_url(self.platform, post_url), own_handle):
                    if comment.id not in seen:
                        seen.add(comment.id)
                        comments.append(comment)
            return comments[:limit]
        finally:
            watch.close()

    async def read_all_comments(self, page, own_handle: str, limit: int = 200) -> list[tuple[Post, Comment]]:
        """Every recent comment on the account's videos from TikTok Studio's "Tất cả bình luận" page, in one load.

        The page asks ``/tiktokstudio/api/web/commentsV2`` itself (signed by TikTok's own code); Relay only reads the
        answers. Older comments come in as the list scrolls. Each row names its video, so nothing gets mixed up.
        """
        if not own_handle:
            raise NotSupported("Chưa biết tài khoản TikTok để đọc TikTok Studio.")
        watch = ResponseWatch(page, (STUDIO_API,))
        try:
            await goto(page, STUDIO_COMMENTS, wait=3)
            await self._check(page)
            if "tiktokstudio" not in page.url:
                raise NotSupported(f"TikTok Studio không mở được (chuyển sang {page.url}).")
            rows: list[tuple[Post, Comment]] = []
            ids: set[str] = set()
            used = 0
            for _ in range(STUDIO_PAGES):
                answer = await watch.wait(lambda item: isinstance(item["json"], dict) and "comments" in item["json"], 15)
                if answer is None:
                    if not used:
                        raise NotSupported("TikTok Studio không trả danh sách bình luận.")
                    break
                fresh = watch.items[used:]
                used = len(watch.items)
                more = False
                for item in fresh:
                    payload = item["json"] if isinstance(item["json"], dict) else {}
                    if payload.get("status_code") not in (None, 0, "0"):
                        raise NotSupported(f"TikTok Studio từ chối: {payload.get('status_msg') or payload.get('status_code')}")
                    more = more or bool(payload.get("hasMore"))
                    for post, comment in parse_studio_comments(payload, own_handle):
                        if comment.id not in ids:
                            ids.add(comment.id)
                            rows.append((post, comment))
                watch.items.clear()
                used = 0
                if not more or len(rows) >= limit:
                    break
                await self._scroll_studio_list(page)
            return rows[:limit]
        finally:
            watch.close()

    async def _scroll_studio_list(self, page) -> None:
        """Scroll the comment list (its own scroll box, not the window) so TikTok loads the next page."""
        await page.evaluate(
            """() => {
                const boxes = [...document.querySelectorAll('*')].filter(e => e.scrollHeight > e.clientHeight + 40 &&
                    /auto|scroll/.test(getComputedStyle(e).overflowY));
                boxes.sort((a, b) => b.scrollHeight - a.scrollHeight);
                (boxes[0] || document.scrollingElement).scrollBy(0, 4000);
            }"""
        )
        await page.mouse.wheel(0, 2500)
        await pause(1.5, 2.5)
        await self._check(page)

    async def _reply_box(self, page, reply_to: Comment):
        """Click "Trả lời" under the target comment; TikTok then opens a reply box of its own under it
        (``comment-reply-input``, "Thêm câu trả lời..."), separate from the video's comment box."""
        snippet = reply_to.text.strip()[:40]
        author = (reply_to.author_id or "").lstrip("@").casefold()
        items = page.locator('[data-e2e="comment-level-1"], [data-e2e="comment-level-2"]')
        target = container = None
        for _ in range(4):
            for index in range(min(await items.count(), 80)):
                item = items.nth(index)
                try:
                    if not same_text(await item.inner_text(), snippet):
                        continue
                    box = item.locator(f"xpath=ancestor::div[.//*[{REPLY_BUTTON_XPATH}]][1]")
                    if not await _written_by(box, author, reply_to.author):
                        continue  # same words from someone else
                    target, container = item, box
                    break
                except Exception:
                    continue
            if target is not None:
                break
            await page.mouse.wheel(0, 700)  # older comments load as the panel scrolls
            await pause(1.0, 1.6)
        if target is None or container is None:
            raise CommentUnavailable("Không tìm thấy bình luận cần trả lời trên video (có thể đã bị xóa).")
        button = await first_visible(page, (REPLY_BUTTON,), timeout=3, within=container)
        if button is None:
            raise CommentUnavailable("Không thấy nút Trả lời của bình luận này.")
        await pause(0.4, 1.0)
        await click_like_person(page, button)
        await pause(0.8, 1.5)
        box = await first_visible(page, REPLY_BOX, timeout=6)
        if box is None:
            raise CommentUnavailable("Bấm Trả lời nhưng không thấy ô trả lời.")
        return box

    async def send(self, page, post_url: str, text: str, *, reply_to: Comment | None = None, on_submit: SubmitHook | None = None) -> SendOutcome:
        await self._open_video(page, post_url)
        if reply_to:
            box = await self._reply_box(page, reply_to)
            post_selectors = REPLY_POST
        else:
            box = await first_visible(page, COMMENT_BOX, timeout=8)
            post_selectors = COMMENT_POST
        if box is None:
            raise CommentUnavailable("Không thấy ô bình luận (video có thể đã tắt bình luận).")
        await type_like_person(page, box, text)
        typed = await editor_text(box)
        if not same_text(typed, text[:20]):
            return SendOutcome("failed", error="Ô bình luận không nhận đủ nội dung đã gõ; chưa gửi.")
        button = await first_visible(page, tuple(f'{selector}:not([aria-disabled="true"])' for selector in post_selectors), timeout=5)
        if button is None:
            return SendOutcome("failed", error="Nút Đăng của TikTok không bấm được; chưa gửi.")
        watch = ResponseWatch(page, ("/api/comment/publish",), method="POST")
        try:
            await fire(on_submit)
            await click_like_person(page, button)
            answer = await watch.wait(lambda item: isinstance(item["json"], dict), 20)
        finally:
            watch.close()
        if answer is None:
            return SendOutcome("uncertain", error="Đã bấm gửi nhưng TikTok không trả lời; hãy kiểm tra trên video trước khi gửi lại.")
        payload = answer["json"]
        code = payload.get("status_code", payload.get("statusCode"))
        comment = payload.get("comment") or {}
        cid = str(comment.get("cid") or "")
        if str(code) in {"0", "None"}:
            if cid and reply_to and reply_to.id not in {str(comment.get("reply_id") or ""), str(comment.get("reply_to_reply_id") or "")}:
                return SendOutcome(
                    "uncertain",
                    comment_id=cid,
                    error="TikTok đã đăng nhưng không phải là trả lời của đúng bình luận; hãy kiểm tra trên video.",
                )
            if cid:
                return SendOutcome("ok", comment_id=cid, url=normalize_post_url(self.platform, post_url))
            return SendOutcome("uncertain", error="TikTok nhận yêu cầu nhưng không trả mã bình luận; hãy kiểm tra trên video.")
        message = str(payload.get("status_msg") or payload.get("message") or f"mã {code}")
        if str(code) in {"8", "2053"}:
            raise CommentBlocked("login", f"TikTok từ chối: {message}")
        return SendOutcome("failed", error=f"TikTok từ chối bình luận: {message}")
