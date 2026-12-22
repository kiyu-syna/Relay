"""YouTube comments on the watch page (youtube.com/watch), as checked on the live site in December 2026.

Shorts are opened as ``/watch?v=`` so the full comment section is there. A reply opens the video with ``&lc=<id>``:
YouTube then shows that comment first and marks it as the linked comment. Sending waits for the answer to
``youtubei/v1/comment/create_comment`` (or ``create_comment_reply``), which carries the new comment's id.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, quote, urlsplit

from profile_automation.commenters.base import (
    Comment,
    CommentAdapter,
    CommentBlocked,
    CommentUnavailable,
    OwnAccount,
    Post,
    ResponseWatch,
    SendOutcome,
    SubmitHook,
    check_captcha,
    editor_text,
    fire,
    first_visible,
    goto,
    json_walk,
    normalize_post_url,
    pause,
    relative_to_unix,
    same_text,
    type_like_person,
)

BASE = "https://www.youtube.com"
SIGNED_IN = ("#avatar-btn", "button#avatar-btn", "ytd-topbar-menu-button-renderer #avatar-btn")
PLACEHOLDER = ("#comments #simplebox-placeholder",)
EDITOR = ("#comments ytd-commentbox #contenteditable-root", "#comments #contenteditable-root")
SUBMIT = ("#comments ytd-commentbox #submit-button button:not([disabled])", "#comments #submit-button button:not([disabled])")
LINKED = "ytd-comment-view-model[is-linked-comment], ytd-comment-renderer[is-linked-comment], #comment[linked]"
VIDEO_ID = re.compile(r"(?:v=|/shorts/|youtu\.be/|/live/)([A-Za-z0-9_-]{11})")

READ_JS = r"""(limit) => {
  const out = [];
  for (const thread of document.querySelectorAll('#comments ytd-comment-thread-renderer')) {
    const view = thread.querySelector('ytd-comment-view-model, ytd-comment-renderer');
    if (!view) continue;
    const link = view.querySelector('#published-time-text a');
    const href = link ? link.getAttribute('href') || '' : '';
    const id = (href.match(/[?&]lc=([^&]+)/) || [])[1] || '';
    const author = view.querySelector('#author-text');
    out.push({
      id,
      text: (view.querySelector('#content-text') || {}).innerText || '',
      author: ((author || {}).innerText || '').trim(),
      handle: ((author && author.getAttribute('href')) || '').replace(/^\//, ''),
      when: link ? link.innerText : '',
    });
    if (out.length >= limit) break;
  }
  return out;
}"""


def video_id(url: str) -> str:
    match = VIDEO_ID.search(str(url or ""))
    return match.group(1) if match else ""


def watch_url(vid: str, comment_id: str = "") -> str:
    return f"{BASE}/watch?v={vid}" + (f"&lc={quote(comment_id)}" if comment_id else "")


def comment_id_from(payload) -> str:
    for node in json_walk(payload):
        cid = node.get("commentId")
        if isinstance(cid, str) and cid:
            return cid
    return ""


class YouTubeCommenter(CommentAdapter):
    platform = "youtube"
    label = "YouTube"

    async def _check(self, page) -> None:
        url = str(page.url or "").lower()
        if "accounts.google.com" in url or "/signin" in url:
            raise CommentBlocked("login", "YouTube đã hết phiên đăng nhập; hãy mở hồ sơ và đăng nhập lại.")
        if "/oops" in url or "/disabled" in url:
            raise CommentBlocked("restricted", "Tài khoản YouTube đang bị giới hạn.")
        await check_captcha(page)

    async def _require_signed_in(self, page) -> None:
        if await first_visible(page, SIGNED_IN, timeout=8) is None:
            raise CommentBlocked("login", "YouTube chưa đăng nhập trong hồ sơ này.")

    async def own_account(self, page) -> OwnAccount:
        await goto(page, f"{BASE}/profile", wait=3)
        await self._check(page)
        url = page.url.split("?")[0].rstrip("/")
        if "/channel/" not in url and "/@" not in url:
            raise CommentBlocked("login", "Không xác định được kênh YouTube của tài khoản (có thể chưa tạo kênh).")
        html = await page.content()
        match = re.search(r'"vanityChannelUrl":"https?://www\.youtube\.com/(@[^"]+)"', html)
        handle = match.group(1) if match else ""
        name_match = re.search(r'<meta property="og:title" content="([^"]*)"', html)
        return OwnAccount(profile_url=url, handle=handle, name=name_match.group(1) if name_match else handle)

    async def list_posts(self, page, profile_url: str, limit: int = 10) -> list[Post]:
        base = normalize_post_url(self.platform, profile_url).split("?")[0].rstrip("/")
        base = re.sub(r"/(videos|shorts|featured|streams)$", "", base)
        posts: list[Post] = []
        seen: set[str] = set()
        for tab in ("shorts", "videos"):
            await goto(page, f"{base}/{tab}", wait=3)
            await self._check(page)
            # The title (kept for the AI, so a reply can fit the video) sits in the grid item, not in the link.
            rows = await page.evaluate(
                """() => [...document.querySelectorAll('a[href*="/shorts/"], a[href*="/watch?v="]')].map(a => {
                     const item = a.closest('ytd-rich-item-renderer, ytd-grid-video-renderer, ytm-shorts-lockup-view-model, ytd-reel-item-renderer');
                     const t = item && item.querySelector('#video-title, h3 [role="text"], h3, [title]');
                     const title = t ? (t.getAttribute('title') || t.textContent || '') : (a.getAttribute('title') || '');
                     return {href: a.href, title: title.trim()};
                   })"""
            )
            for row in rows:
                vid = video_id(row.get("href"))
                title = re.sub(r"\s+", " ", str(row.get("title") or "")).strip()
                if vid and vid not in seen:
                    seen.add(vid)
                    posts.append(Post(url=watch_url(vid), id=vid, text=title))
                elif vid and title:
                    for post in posts:  # the thumbnail link came first, the titled one after
                        if post.id == vid and not post.text:
                            post.text = title
            if len(posts) >= limit:
                break
        return posts[:limit]

    async def search_posts(self, page, keyword: str, limit: int = 10) -> list[Post]:
        # sp=CAI%3D: sorted by upload date, so a rule keeps finding new videos rather than the same top ones.
        await goto(page, f"{BASE}/results?search_query={quote(keyword)}&sp=CAI%253D", wait=3)
        await self._check(page)
        rows = await page.evaluate(
            # The first link of a result is its thumbnail, whose text is the overlay ("11:42 Đang phát"): the title
            # is read from the title element, and the channel handle is kept so the account skips its own videos.
            """() => [...document.querySelectorAll('ytd-video-renderer, ytd-reel-item-renderer, ytm-shorts-lockup-view-model')].map(r => {
                 const link = r.querySelector('a#video-title, a#video-title-link, a[href*="/shorts/"], a[href*="/watch?v="]');
                 const t = r.querySelector('#video-title, h3 [role="text"], h3');
                 const ch = r.querySelector('ytd-channel-name a[href^="/@"], #channel-name a[href^="/@"], a[href^="/@"]');
                 const title = t ? (t.getAttribute('title') || t.textContent || '').trim() : '';
                 return link ? {href: link.href, title, channel: ch ? ch.getAttribute('href').slice(1) : ''} : null;
               }).filter(Boolean)"""
        )
        posts: list[Post] = []
        for row in rows:
            vid = video_id(row.get("href"))
            if vid and all(post.id != vid for post in posts):
                title = re.sub(r"\s+", " ", str(row.get("title") or "")).strip()
                posts.append(Post(url=watch_url(vid), id=vid, text=title, author=str(row.get("channel") or "")))
        return posts[:limit]

    async def _open(self, page, post_url: str, comment_id: str = "") -> str:
        url = normalize_post_url(self.platform, post_url)
        vid = video_id(url)
        if not vid:
            raise CommentUnavailable("Link YouTube không có mã video.")
        await goto(page, watch_url(vid, comment_id), wait=3)
        await self._check(page)
        await self._require_signed_in(page)
        try:
            await page.evaluate("() => document.querySelectorAll('video').forEach(v => { try { v.pause(); } catch (_) {} })")
        except Exception:
            pass
        # The comment section is an empty frame until it is scrolled into view; then YouTube loads the box and the
        # first comments (or a "comments are turned off" message).
        loaded = "#comments #simplebox-placeholder, #comments ytd-comment-thread-renderer, #comments #message:not(:empty)"
        for step in range(16):
            if await page.locator(loaded).count():
                break
            if step % 4 == 0:
                try:
                    await page.evaluate("() => { const c = document.querySelector('#comments'); if (c) c.scrollIntoView({block: 'start'}); }")
                except Exception:
                    pass
            await page.mouse.wheel(0, 450)
            await pause(0.7, 1.3)
        message = page.locator("#comments #message")
        if await message.count() and await message.first.is_visible():
            text = (await message.first.inner_text()).strip()
            if text:
                raise CommentUnavailable(f"Video đã tắt bình luận: {text[:80]}")
        return vid

    async def post_text(self, page) -> str:
        try:
            return str(await page.locator("#title h1, ytd-watch-metadata #title").first.inner_text(timeout=3000)).strip()
        except Exception:
            return ""

    async def read_comments(self, page, post_url: str, limit: int = 30, own_handle: str = "") -> list[Comment]:
        vid = await self._open(page, post_url)
        rows: list[dict] = []
        try:
            await page.locator("#comments ytd-comment-thread-renderer").first.wait_for(timeout=8000)
        except Exception:
            return []  # no comment loaded: the video has none (yet)
        for _ in range(4):
            rows = await page.evaluate(READ_JS, limit)
            if len(rows) >= limit:
                break
            await page.mouse.wheel(0, 900)
            await pause(1.0, 1.8)
        comments = []
        for row in rows:
            if not row.get("id") or not str(row.get("text") or "").strip():
                continue
            handle = str(row.get("handle") or "")
            comments.append(
                Comment(
                    id=row["id"],
                    post_url=watch_url(vid),
                    text=str(row["text"]).strip(),
                    author=str(row.get("author") or handle),
                    author_id=handle,
                    created_at=relative_to_unix(row.get("when")),
                    mine=bool(own_handle) and handle.casefold() == own_handle.casefold(),
                )
            )
        return comments[:limit]

    async def send(self, page, post_url: str, text: str, *, reply_to: Comment | None = None, on_submit: SubmitHook | None = None) -> SendOutcome:
        vid = await self._open(page, post_url, reply_to.id if reply_to else "")
        if reply_to:
            linked = page.locator(LINKED).first
            try:
                await linked.wait_for(timeout=10000)
            except Exception:
                raise CommentUnavailable("Không thấy bình luận cần trả lời (có thể đã bị xóa).") from None
            button = await first_visible(page, ("#reply-button-end button", "#reply-button-end a"), timeout=6, within=linked)
            if button is None:
                raise CommentUnavailable("Không thấy nút Phản hồi (tài khoản có thể chưa tạo kênh).")
            await button.scroll_into_view_if_needed(timeout=5000)
            await pause(0.4, 1.0)
            await button.click(timeout=6000)
            box = await first_visible(page, ("#reply-dialog #contenteditable-root",), timeout=8, within=linked)
            submit_selectors = ("#reply-dialog #submit-button button:not([disabled])",)
            scope = linked
            hint = "comment/create_comment_reply"
        else:
            placeholder = await first_visible(page, PLACEHOLDER, timeout=10)
            if placeholder is None:
                raise CommentUnavailable("Không thấy ô bình luận (tài khoản có thể chưa tạo kênh).")
            await placeholder.scroll_into_view_if_needed(timeout=5000)
            await pause(0.3, 0.8)
            await placeholder.click(timeout=6000)
            box = await first_visible(page, EDITOR, timeout=8)
            submit_selectors = SUBMIT
            scope = None
            hint = "comment/create_comment"
        if box is None:
            raise CommentUnavailable("Không mở được ô nhập bình luận YouTube.")
        await type_like_person(page, box, text)
        if not same_text(await editor_text(box), text[:20]):
            return SendOutcome("failed", error="Ô bình luận không nhận đủ nội dung đã gõ; chưa gửi.")
        button = await first_visible(page, submit_selectors, timeout=6, within=scope)
        if button is None:
            return SendOutcome("failed", error="Nút gửi bình luận YouTube không bấm được.")
        watch = ResponseWatch(page, (hint,), method="POST")
        try:
            await fire(on_submit)
            await button.click(timeout=6000)
            answer = await watch.wait(lambda item: item["status"] > 0, 20)
        finally:
            watch.close()
        if answer is None:
            return SendOutcome("uncertain", error="Đã bấm gửi nhưng YouTube không trả lời; hãy kiểm tra video trước khi gửi lại.")
        if answer["status"] >= 400:
            return SendOutcome("failed", error=f"YouTube từ chối bình luận (HTTP {answer['status']}).")
        cid = comment_id_from(answer["json"])
        if cid:
            return SendOutcome("ok", comment_id=cid, url=watch_url(vid, cid))
        return SendOutcome("uncertain", error="YouTube nhận yêu cầu nhưng không trả mã bình luận (có thể đang chờ duyệt).")


def lc_of(url: str) -> str:
    try:
        return (parse_qs(urlsplit(url).query).get("lc") or [""])[0]
    except Exception:
        return ""
