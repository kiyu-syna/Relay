"""Replies on Threads (threads.com). On Threads a comment is a reply post with its own address.

Posts and replies are read from the data the page itself receives (the JSON inside the HTML, then its GraphQL
answers), not from the text on screen: it names each reply's author, time and what it answers, in any language.
Sending waits for the answer to ``configure_text_only_post``, which holds the new reply's code.
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterator
from urllib.parse import quote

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
    int_or_zero,
    json_walk,
    normalize_post_url,
    pause,
    same_text,
    type_like_person,
)
from profile_automation.uploaders.threads_uploader import (
    CONFIGURE_HINT,
    EDITOR,
    HOME_URL,
    POST_URL,
    post_from_configure,
    threads_page_problem,
    threads_post_url,
)

BASE = "https://www.threads.com"
GRAPHQL_HINT = "/graphql"
SEND_RE = re.compile(r"^\s*(Reply|Post|Câu trả lời|Trả lời|Đăng|回复|回覆|发布|發佈|Responder|Répondre|Antworten|Balas|返信|답글)\s*$", re.I)
RESTRICTED_RE = re.compile(r"(feedback_required|checkpoint|challenge|login_required|restrict|hạn chế)", re.I)
SCRIPT_RE = re.compile(r'<script type="application/json"[^>]*>(.*?)</script>', re.S)


def json_in_html(html: str) -> list[Any]:
    """The JSON blocks of a page that mention a post."""
    found = []
    for text in SCRIPT_RE.findall(str(html or "")):
        if '"code"' not in text:
            continue
        try:
            found.append(json.loads(text))
        except ValueError:
            continue
    return found


def is_post(node: Any) -> bool:
    return (
        isinstance(node, dict)
        and isinstance(node.get("code"), str)
        and bool(node["code"])
        and isinstance(node.get("user"), dict)
        and bool(node["user"].get("username"))
    )


def post_text(node: dict) -> str:
    caption = node.get("caption")
    return str((caption or {}).get("text") or "").strip() if isinstance(caption, dict) else ""


def nodes_of(connection: Any) -> list[dict]:
    """The nodes of a GraphQL connection (``{"edges": [{"node": …}]}``)."""
    edges = connection.get("edges") if isinstance(connection, dict) else None
    rows = [edge.get("node") for edge in edges or [] if isinstance(edge, dict)]
    return [node for node in rows if isinstance(node, dict)]


def threads_in(payloads: list[Any], key: str) -> Iterator[dict]:
    """The first post of every thread listed under ``key`` ("mediaData" on a profile, "searchResults" in search)."""
    for payload in payloads:
        for holder in json_walk(payload):
            for row in nodes_of(holder.get(key)):
                thread = row.get("thread") if isinstance(row.get("thread"), dict) else row
                items = thread.get("thread_items")
                first = items[0].get("post") if isinstance(items, list) and items and isinstance(items[0], dict) else None
                if is_post(first):
                    yield first


def replies_in(payloads: list[Any], own: str = "") -> Iterator[tuple[dict, str]]:
    """``(reply, parent code)`` for each reply under the open post; the parent is "" for a direct reply.

    An author's first reply to their own post is kept apart, as the thread's continuation (``self_thread``). It counts
    as a comment only for the account itself (``own``): on someone else's post it is part of the post.
    """
    for payload in payloads:
        for holder in json_walk(payload):
            for node in nodes_of((holder.get("self_thread") or {}).get("posts")) if own else ():
                if is_post(node) and str(node["user"]["username"]).casefold() == own:
                    yield node, ""
            for group in nodes_of(holder.get("direct_replies")):
                chain = [node for node in nodes_of(group.get("posts")) if is_post(node)]
                for index, node in enumerate(chain):
                    yield node, chain[0]["code"] if index else ""


class ThreadsCommenter(CommentAdapter):
    platform = "threads"
    label = "Threads"

    async def _check(self, page) -> None:
        problem = threads_page_problem(page.url)
        if problem:
            raise CommentBlocked("login" if "/login" in str(page.url).lower() else "verification", problem)
        # Signed out, posts and profiles still open; only the "Log in" links tell the difference.
        if await page.locator('a[href*="/login"]').count():
            raise CommentBlocked("login", "Threads đã hết phiên đăng nhập; hãy mở hồ sơ và đăng nhập lại.")
        await check_captcha(page)

    async def _load(self, page, url: str) -> tuple[ResponseWatch, list[Any]]:
        """Open ``url``; the page's embedded data plus a watch (close it) that collects what it fetches later."""
        watch = ResponseWatch(page, (GRAPHQL_HINT,), method="POST", limit=200)
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
            embedded = json_in_html(await response.text()) if response else []
            await pause(4, 5.5)
            await self._check(page)
        except BaseException:
            watch.close()
            raise
        return watch, embedded

    async def own_account(self, page) -> OwnAccount:
        await page.goto(HOME_URL, wait_until="domcontentloaded", timeout=45_000)
        await pause(3, 4)
        handle = ""
        for _ in range(16):
            await self._check(page)
            # Links outside the posts of the feed: the menu's own-profile link comes first.
            handle = str(
                await page.evaluate(
                    """() => { const own = [...document.querySelectorAll('a[href^="/@"]')]
                        .find(a => !a.closest('[data-pressable-container]') && /^\\/@[\\w.]+\\/?$/.test(a.getAttribute('href')));
                      return own ? own.getAttribute('href') : ''; }"""
                )
                or ""
            ).strip("/@")
            if handle:
                break
            await pause(0.4, 0.6)
        if not handle:
            raise CommentBlocked("login", "Không xác định được tài khoản Threads đang đăng nhập.")
        return OwnAccount(profile_url=f"{BASE}/@{handle}", handle=handle, name=handle)

    async def _threads(self, page, url: str, key: str, limit: int, author: str = "") -> list[Post]:
        watch, payloads = await self._load(page, url)
        posts: dict[str, Post] = {}

        def collect() -> None:
            for node in threads_in(payloads + [item["json"] for item in watch.items], key):
                name = str(node["user"]["username"])
                if author and name.casefold() != author:
                    continue  # a repost of someone else's thread
                info = node.get("text_post_app_info") if isinstance(node.get("text_post_app_info"), dict) else {}
                count = info.get("direct_reply_count")
                posts.setdefault(
                    node["code"],
                    Post(
                        url=POST_URL.format(name, node["code"]),
                        id=node["code"],
                        text=post_text(node),
                        author=name,
                        created_at=int_or_zero(node.get("taken_at")),
                        comments=int(count) if isinstance(count, int) else -1,
                    ),
                )

        try:
            collect()
            for _ in range(4):
                if len(posts) >= limit:
                    break
                before = len(posts)
                await page.mouse.wheel(0, 2200)
                await pause(1.4, 2.2)
                collect()
                if len(posts) == before:
                    break
        finally:
            watch.close()
        return list(posts.values())[:limit]

    async def list_posts(self, page, profile_url: str, limit: int = 10) -> list[Post]:
        url = normalize_post_url(self.platform, profile_url)
        match = re.search(r"/@([A-Za-z0-9._]+)", url)
        if not match:
            raise CommentUnavailable("Link Threads không phải link trang cá nhân.")
        return await self._threads(page, f"{BASE}/@{match[1]}", "mediaData", limit, match[1].casefold())

    async def search_posts(self, page, keyword: str, limit: int = 10) -> list[Post]:
        url = f"{BASE}/search?q={quote(keyword)}&serp_type=default&filter=recent"
        return await self._threads(page, url, "searchResults", limit)

    async def _open(self, page, post_url: str) -> tuple[ResponseWatch, list[Any], str, str]:
        url = threads_post_url(normalize_post_url(self.platform, post_url).replace("threads.net", "threads.com"))
        if not url:
            raise CommentUnavailable("Link Threads không phải link bài đăng.")
        handle, code = url.rsplit("/@", 1)[-1].split("/post/")
        watch, payloads = await self._load(page, url)
        try:
            try:
                await page.locator(f'a[href*="/post/{code}"] time').first.wait_for(timeout=12_000)
            except Exception:
                await self._check(page)
                raise CommentUnavailable("Bài Threads không còn hoặc không xem được.") from None
            # Threads sends the address of a removed post to its author's profile.
            if code not in page.url:
                raise CommentUnavailable("Bài Threads không còn hoặc không xem được.")
        except BaseException:
            watch.close()
            raise
        return watch, payloads, handle, code

    async def read_comments(self, page, post_url: str, limit: int = 30, own_handle: str = "") -> list[Comment]:
        watch, payloads, handle, code = await self._open(page, post_url)
        found: dict[str, Comment] = {}
        own = own_handle.strip("@").casefold()

        def collect() -> None:
            for node, parent in replies_in(payloads + [item["json"] for item in watch.items], own):
                text = post_text(node)
                if not text or node["code"] == code:
                    continue
                user = node["user"]
                found.setdefault(
                    node["code"],
                    Comment(
                        id=node["code"],
                        post_url=POST_URL.format(handle, code),
                        text=text,
                        author=str(user.get("full_name") or user["username"]),
                        author_id=str(user["username"]),
                        created_at=int_or_zero(node.get("taken_at")),
                        is_reply=bool(parent),
                        parent_id=parent,
                        mine=bool(own) and str(user["username"]).casefold() == own,
                    ),
                )

        try:
            collect()
            for _ in range(6):
                if len(found) >= limit:
                    break
                before = len(found)
                await page.mouse.wheel(0, 2200)
                await pause(1.4, 2.2)
                collect()
                if len(found) == before:
                    break
        finally:
            watch.close()
        return list(found.values())[:limit]

    async def send(self, page, post_url: str, text: str, *, reply_to: Comment | None = None, on_submit: SubmitHook | None = None) -> SendOutcome:
        # Replying to a reply is replying on that reply's own page.
        target = POST_URL.format(reply_to.author_id, reply_to.id) if reply_to and reply_to.author_id else post_url
        opened, _payloads, handle, _code = await self._open(page, target)
        opened.close()
        box = await self._reply_box(page, handle)
        await type_like_person(page, box, text)
        if not same_text(await editor_text(box), text[:20]):
            return SendOutcome("failed", error="Ô trả lời không nhận đủ nội dung đã gõ; chưa gửi.")
        button = await self._send_button(box)
        if button is None:
            return SendOutcome("failed", error="Không thấy nút gửi câu trả lời của Threads.")
        watch = ResponseWatch(page, (CONFIGURE_HINT,), method="POST")
        try:
            await fire(on_submit)
            await button.click(timeout=6000)
            answer = await watch.wait(lambda item: any(post_from_configure(item["status"], item["json"])), 25)
        finally:
            watch.close()
        if answer is None:
            await self._check(page)
            return SendOutcome("uncertain", error="Đã bấm gửi nhưng Threads không trả lời; hãy kiểm tra trước khi gửi lại.")
        code, user, error = post_from_configure(answer["status"], answer["json"])
        if code:
            await pause(1.0, 1.8)
            return SendOutcome("ok", comment_id=code, url=POST_URL.format(user or "_", code))
        if RESTRICTED_RE.search(error):
            raise CommentBlocked("restricted", f"Threads đang hạn chế tài khoản: {error}")
        return SendOutcome("failed", error=f"Threads từ chối: {error}")

    async def _reply_box(self, page, handle: str):
        """The page's own reply box, which names who it answers ("Reply to <handle>...")."""
        boxes = page.locator(EDITOR)
        for _ in range(20):
            for index in range(await boxes.count()):
                box = boxes.nth(index)
                hint = str(await box.get_attribute("aria-placeholder") or "")
                if handle.casefold() in hint.casefold() and await box.is_visible():
                    return box
            await pause(0.4, 0.6)
        raise CommentUnavailable("Không thấy ô trả lời (tác giả có thể đã giới hạn người được trả lời).")

    async def _send_button(self, box):
        # The small bar around the box holds "expand" and "send"; the post's own buttons are further out.
        bar = box.locator("xpath=ancestor::*[count(.//*[@role='button'])>=2][1]")
        if not await bar.count() or await bar.locator("time").count():
            return None
        buttons = bar.get_by_role("button")
        named = bar.get_by_role("button", name=SEND_RE)
        if await named.count() == 1:
            return named
        return buttons.last if await buttons.count() == 2 else None
