"""Replies on X (x.com). On X a comment is a reply post.

X sends the account to ``/account/access`` when it wants a human check (phone QR scan, Arkose). Relay stops there
and asks the person to finish it in the profile; it never solves or bypasses it.
Sending waits for the answer to the ``CreateTweet`` GraphQL request, which holds the new post's id.
"""
from __future__ import annotations

import re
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
    first_visible,
    goto,
    json_walk,
    normalize_post_url,
    pause,
    same_text,
    type_like_person,
)

BASE = "https://x.com"
STATUS = re.compile(r"/([A-Za-z0-9_]{1,15})/status/(\d{5,})")
TEXTBOX = ('[data-testid="tweetTextarea_0"]', 'div[role="textbox"][data-testid^="tweetTextarea"]')
SUBMIT = ('[data-testid="tweetButtonInline"]:not([aria-disabled="true"])', '[data-testid="tweetButton"]:not([aria-disabled="true"])')

READ_JS = r"""(limit) => {
  const out = [];
  for (const article of document.querySelectorAll('article[data-testid="tweet"]')) {
    const link = [...article.querySelectorAll('a[href*="/status/"]')].find(a => a.querySelector('time'));
    if (!link) continue;
    const m = (link.getAttribute('href') || '').match(/^\/([A-Za-z0-9_]+)\/status\/(\d+)/);
    if (!m) continue;
    const name = article.querySelector('[data-testid="User-Name"]');
    out.push({handle: m[1], id: m[2], text: (article.querySelector('[data-testid="tweetText"]') || {}).innerText || '',
              author: name ? name.innerText.split('\n')[0] : m[1], when: link.querySelector('time').getAttribute('datetime') || ''});
    if (out.length >= limit) break;
  }
  return out;
}"""


def status_parts(url: str) -> tuple[str, str]:
    match = STATUS.search(str(url or ""))
    return (match.group(1), match.group(2)) if match else ("", "")


def _iso(value: str) -> int:
    from datetime import datetime

    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


class XCommenter(CommentAdapter):
    platform = "x"
    label = "X"

    async def _check(self, page) -> None:
        url = str(page.url or "").lower()
        if "/account/access" in url:
            raise CommentBlocked(
                "verification",
                "X đang yêu cầu xác minh bạn là người (quét mã QR bằng điện thoại). Hãy mở hồ sơ và tự hoàn tất; "
                "Relay không vượt bước này.",
            )
        if "/i/flow/login" in url or url.rstrip("/").endswith("/login"):
            raise CommentBlocked("login", "X đã hết phiên đăng nhập; hãy mở hồ sơ và đăng nhập lại.")
        if "/account/suspended" in url or "/account/locked" in url:
            raise CommentBlocked("restricted", "Tài khoản X đang bị khóa hoặc tạm ngưng.")
        await check_captcha(page)

    async def own_account(self, page) -> OwnAccount:
        await goto(page, f"{BASE}/home", wait=4)
        await self._check(page)
        link = page.locator('a[data-testid="AppTabBar_Profile_Link"]').first
        try:
            href = await link.get_attribute("href", timeout=8000)
        except Exception:
            href = ""
        handle = str(href or "").strip("/")
        if not handle:
            await self._check(page)
            raise CommentBlocked("login", "Không xác định được tài khoản X đang đăng nhập.")
        return OwnAccount(profile_url=f"{BASE}/{handle}", handle=handle, name=handle)

    async def _posts_on_page(self, page, limit: int) -> list[Post]:
        rows = await page.evaluate(READ_JS, limit * 2)
        posts: list[Post] = []
        for row in rows:
            if all(post.id != row["id"] for post in posts):
                posts.append(Post(url=f"{BASE}/{row['handle']}/status/{row['id']}", id=row["id"], text=row.get("text") or "", author=row["handle"], created_at=_iso(row.get("when"))))
        return posts[:limit]

    async def list_posts(self, page, profile_url: str, limit: int = 10) -> list[Post]:
        url = normalize_post_url(self.platform, profile_url).replace("twitter.com", "x.com")
        await goto(page, url, wait=4)
        await self._check(page)
        handle = url.rstrip("/").rsplit("/", 1)[-1].casefold()
        return [post for post in await self._posts_on_page(page, limit * 2) if post.author.casefold() == handle][:limit]

    async def search_posts(self, page, keyword: str, limit: int = 10) -> list[Post]:
        await goto(page, f"{BASE}/search?q={quote(keyword)}&f=live", wait=4)
        await self._check(page)
        return await self._posts_on_page(page, limit)

    async def _open(self, page, post_url: str) -> tuple[str, str]:
        url = normalize_post_url(self.platform, post_url).replace("twitter.com", "x.com")
        handle, sid = status_parts(url)
        if not sid:
            raise CommentUnavailable("Link X không phải link bài đăng.")
        await goto(page, f"{BASE}/{handle}/status/{sid}", wait=4)
        await self._check(page)
        try:
            await page.locator('article[data-testid="tweet"]').first.wait_for(timeout=12000)
        except Exception:
            await self._check(page)
            raise CommentUnavailable("Bài X không còn hoặc không xem được.") from None
        return handle, sid

    async def read_comments(self, page, post_url: str, limit: int = 30, own_handle: str = "") -> list[Comment]:
        handle, sid = await self._open(page, post_url)
        for _ in range(2):
            await page.mouse.wheel(0, 900)
            await pause(1.0, 1.8)
        rows = await page.evaluate(READ_JS, limit + 1)
        comments = []
        for row in rows:
            if row["id"] == sid or not str(row.get("text") or "").strip():
                continue
            comments.append(
                Comment(
                    id=row["id"],
                    post_url=f"{BASE}/{handle}/status/{sid}",
                    text=str(row["text"]).strip(),
                    author=str(row.get("author") or row["handle"]),
                    author_id=row["handle"],
                    created_at=_iso(row.get("when")),
                    is_reply=True,
                    parent_id=sid,
                    mine=bool(own_handle) and row["handle"].casefold() == own_handle.casefold(),
                )
            )
        return comments[:limit]

    async def send(self, page, post_url: str, text: str, *, reply_to: Comment | None = None, on_submit: SubmitHook | None = None) -> SendOutcome:
        # Replying to a reply on X is replying to that reply's own post.
        target = post_url
        if reply_to and reply_to.author_id:
            target = f"{BASE}/{reply_to.author_id}/status/{reply_to.id}"
        handle, sid = await self._open(page, target)
        box = await first_visible(page, TEXTBOX, timeout=10)
        if box is None:
            raise CommentUnavailable("Không thấy ô trả lời (tác giả có thể đã giới hạn người được trả lời).")
        await type_like_person(page, box, text)
        if not same_text(await editor_text(box), text[:20]):
            return SendOutcome("failed", error="Ô trả lời không nhận đủ nội dung đã gõ; chưa gửi.")
        button = await first_visible(page, SUBMIT, timeout=6)
        if button is None:
            return SendOutcome("failed", error="Nút Trả lời của X không bấm được.")
        watch = ResponseWatch(page, ("/CreateTweet",), method="POST")
        try:
            await fire(on_submit)
            await button.click(timeout=6000)
            answer = await watch.wait(lambda item: item["status"] > 0, 20)
        finally:
            watch.close()
        if answer is None:
            await self._check(page)
            return SendOutcome("uncertain", error="Đã bấm gửi nhưng X không trả lời; hãy kiểm tra trước khi gửi lại.")
        payload = answer["json"] if isinstance(answer["json"], dict) else {}
        new_id = ""
        for node in json_walk(payload.get("data") or {}):
            if isinstance(node.get("rest_id"), str) and node.get("legacy", {}).get("in_reply_to_status_id_str") == sid:
                new_id = node["rest_id"]
                break
        if new_id:
            return SendOutcome("ok", comment_id=new_id, url=f"{BASE}/i/status/{new_id}")
        errors = payload.get("errors") or []
        message = "; ".join(str(error.get("message") or "") for error in errors if isinstance(error, dict)) or f"HTTP {answer['status']}"
        if any(int(error.get("code") or 0) in {326, 64} for error in errors if isinstance(error, dict)):
            raise CommentBlocked("restricted", f"X đã khóa tạm tài khoản: {message}")
        if answer["status"] >= 400 or errors:
            return SendOutcome("failed", error=f"X từ chối: {message}")
        return SendOutcome("uncertain", error="X nhận yêu cầu nhưng không trả mã bài trả lời; hãy kiểm tra trước khi gửi lại.")
