"""Facebook comments on reels and posts (facebook.com), as checked on the live site in December 2026.

A reel opened at ``/reel/<id>`` shows its comment panel on the right, with a box labelled "Bình luận dưới tên …"
("Comment as …"). Facebook's own requests are GraphQL with opaque names, so a comment counts as sent when the
answer to the create request names our text, or when the comment appears on the page.
"""
from __future__ import annotations

import json
import re
from urllib.parse import parse_qs, urlsplit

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
    click_like_person,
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

BASE = "https://www.facebook.com"
TEXTBOX = (
    'div[role="textbox"][contenteditable="true"][aria-label^="Bình luận"]',
    'div[role="textbox"][contenteditable="true"][aria-label^="Viết bình luận"]',
    'div[role="textbox"][contenteditable="true"][aria-label^="Comment"]',
    'div[role="textbox"][contenteditable="true"][aria-label^="Write a comment"]',
    'form div[role="textbox"][contenteditable="true"]',
)
REPLY_TEXTBOX = (
    'div[role="textbox"][contenteditable="true"][aria-label^="Trả lời"]',
    'div[role="textbox"][contenteditable="true"][aria-label^="Phản hồi"]',
    'div[role="textbox"][contenteditable="true"][aria-label^="Reply"]',
)
SUBMIT = (
    'div[role="button"][aria-label="Đăng bình luận"]:not([aria-disabled="true"])',
    'div[role="button"][aria-label="Bình luận"]:not([aria-disabled="true"]) >> visible=true',
    'div[role="button"][aria-label="Comment"]:not([aria-disabled="true"])',
    'div[role="button"][aria-label="Post comment"]:not([aria-disabled="true"])',
    '#focused-state-composer-submit div[role="button"]:not([aria-disabled="true"])',
)
OPEN_COMMENTS = ('div[role="button"][aria-label="Bình luận"]', 'div[role="button"][aria-label="Comment"]')
REPLY_WORDS = ("Trả lời", "Phản hồi", "Reply")
REEL = re.compile(r"/reel/(\d{6,})")

READ_JS = r"""(limit) => {
  // Each comment is an article labelled "Bình luận dưới tên <name> vào <time>" ("Comment by <name> <time>").
  const out = [];
  const timeWord = /^(\d+\s*(giây|phút|giờ|ngày|tuần|tháng|năm|s|m|h|d|w|y)|vừa xong|just now)$/i;
  for (const article of document.querySelectorAll('div[role="article"]')) {
    const label = article.getAttribute('aria-label') || '';
    if (!/bình luận|comment|trả lời|phản hồi|reply/i.test(label)) continue;
    const link = article.querySelector('a[href*="comment_id="]');
    const named = [...article.querySelectorAll('a[role="link"]')].find(a => (a.innerText || '').trim());
    const textNode = article.querySelector('div[dir="auto"]');
    const spans = [...article.querySelectorAll('span')].map(s => (s.innerText || '').trim());
    let when = spans.find(t => timeWord.test(t)) || '';
    if (!when && /vài giây|few seconds/i.test(label)) when = 'vừa xong';
    out.push({href: link ? link.href : '', label, author: named ? named.innerText.trim() : '', text: textNode ? textNode.innerText : '', when,
              reply: /^(phản hồi|trả lời|reply)/i.test(label)});
    if (out.length >= limit) break;
  }
  return out;
}"""


def comment_id_from_href(href: str) -> tuple[str, str]:
    """(comment_id, reply_comment_id) from a Facebook comment permalink."""
    try:
        query = parse_qs(urlsplit(str(href or "")).query)
    except Exception:
        return "", ""
    return (query.get("comment_id") or [""])[0], (query.get("reply_comment_id") or [""])[0]


def created_comment_id(payload, probe: str, parent_id: str = "") -> str:
    """The id of the comment in a GraphQL answer whose text starts with ``probe`` (our new comment), or "".

    Facebook's ids for comments are base64 of "comment:<post>_<comment>" and start with "Y29tbWVudDo"; the
    text sits in the node's ``body`` / ``preferred_body``. Comparing decoded JSON avoids the \\u escapes the raw
    answer uses for Vietnamese letters.
    """
    if payload is None or not probe:
        return ""
    for node in json_walk(payload):
        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id.startswith("Y29tbWVudDo") or node_id == parent_id:
            continue
        body = node.get("body") or node.get("preferred_body") or {}
        if probe in json.dumps(body, ensure_ascii=False):
            return node_id
    return ""


def _login_page(url: str) -> bool:
    lowered = str(url or "").lower()
    return any(part in lowered for part in ("/login", "/checkpoint", "/recover", "two_step_verification"))


class FacebookCommenter(CommentAdapter):
    platform = "facebook"
    label = "Facebook"

    async def _check(self, page) -> None:
        if _login_page(page.url):
            kind = "verification" if "checkpoint" in page.url.lower() else "login"
            raise CommentBlocked(kind, "Facebook đang yêu cầu đăng nhập hoặc xác minh; hãy mở hồ sơ và xử lý.")
        if await page.locator('input[name="email"], input[name="pass"]').count():
            raise CommentBlocked("login", "Facebook đã hết phiên đăng nhập.")
        await check_captcha(page)

    async def own_account(self, page) -> OwnAccount:
        await goto(page, f"{BASE}/me", wait=3)
        await self._check(page)
        url = page.url.split("#")[0]
        if "facebook.com" not in url or url.rstrip("/") == BASE:
            raise CommentBlocked("login", "Không xác định được trang cá nhân Facebook.")
        name = await self._profile_name(page)
        if not name:
            raise CommentBlocked("login", "Không đọc được tên trang cá nhân Facebook.")
        return OwnAccount(profile_url=url, handle=name, name=name)

    @staticmethod
    async def _profile_name(page) -> str:
        """The profile's or Page's own name. A managed Page shows the admin bar ("Quản lý trang") as its first
        <h1> and the tab title is only "Facebook", so the name is read from the page data, then the headings."""
        try:
            found = await page.evaluate(
                """() => {
                  const skip = /^(quản lý trang|manage page|facebook|thông báo|notifications)$/i;
                  const html = document.documentElement.innerHTML;
                  const data = html.match(/"name":"([^"]{2,80})","[^"]*profile_picture/);
                  const heads = [...document.querySelectorAll('[role="main"] h1, [role="main"] h2, h1, h2')]
                    .map(h => (h.innerText || '').trim()).filter(t => t && t.length <= 80 && !skip.test(t));
                  const title = document.title.replace(/^\\(\\d+\\+?\\)\\s*/, '').split(' | ')[0].trim();
                  let fromData = '';
                  if (data) { try { fromData = JSON.parse('"' + data[1] + '"'); } catch (_) { fromData = data[1]; } }
                  return [fromData, heads[0] || '', skip.test(title) ? '' : title];
                }"""
            )
        except Exception:
            return ""
        return next((str(item).strip() for item in found or [] if str(item or "").strip()), "")

    async def list_posts(self, page, profile_url: str, limit: int = 10) -> list[Post]:
        url = normalize_post_url(self.platform, profile_url)
        reels = url + ("&sk=reels_tab" if "profile.php" in url else "/reels")
        await goto(page, reels.replace("//reels", "/reels"), wait=4)
        await self._check(page)
        for _ in range(2):
            await page.mouse.wheel(0, 900)
            await pause(0.8, 1.4)
        links = await page.evaluate("() => [...new Set([...document.querySelectorAll('a[href*=\"/reel/\"]')].map(a => a.href.split('?')[0]))]")
        posts = []
        for link in links:
            match = REEL.search(link)
            if match and all(post.id != match.group(1) for post in posts):
                posts.append(Post(url=f"{BASE}/reel/{match.group(1)}", id=match.group(1)))
        return posts[:limit]

    async def _open(self, page, post_url: str) -> None:
        url = normalize_post_url(self.platform, post_url)
        await goto(page, url, wait=4)
        await self._check(page)
        if "/reel/" not in page.url and "/watch" not in page.url and "/posts/" not in page.url and "/videos/" not in page.url and "story_fbid" not in page.url and "permalink" not in page.url:
            raise CommentUnavailable("Bài Facebook không còn hoặc không xem được.")
        if await first_visible(page, TEXTBOX, timeout=4) is None:
            opener = await first_visible(page, OPEN_COMMENTS, timeout=4)
            if opener is not None:
                await opener.click(timeout=5000)
                await pause(1.2, 2.0)

    async def post_text(self, page) -> str:
        try:
            return str(await page.evaluate(
                "() => { const a = document.querySelector('[role=\"complementary\"] div[dir=\"auto\"], div[data-ad-preview=\"message\"]'); return a ? a.innerText : ''; }"
            ) or "").strip()
        except Exception:
            return ""

    async def read_comments(self, page, post_url: str, limit: int = 30, own_handle: str = "") -> list[Comment]:
        await self._open(page, post_url)
        await pause(1.0, 2.0)
        await self._expand_replies(page)
        rows = await page.evaluate(READ_JS, limit)
        comments: list[Comment] = []
        clean_url = normalize_post_url(self.platform, post_url)
        last_top = ""
        for row in rows:
            cid, reply_cid = comment_id_from_href(row.get("href"))
            text = str(row.get("text") or "").strip()
            if not cid or not text:
                continue
            author = str(row.get("author") or "")
            # Older links carry the parent in comment_id and the reply in reply_comment_id; current ones give a
            # reply its own comment_id and say "Phản hồi bình luận của …" in the label. Replies follow their parent.
            is_reply = bool(reply_cid) or bool(row.get("reply"))
            comment_id = reply_cid or cid
            parent = cid if reply_cid else (last_top if is_reply else "")
            if not is_reply:
                last_top = comment_id
            comments.append(
                Comment(
                    id=comment_id,
                    post_url=clean_url,
                    text=text,
                    author=author,
                    author_id=author,
                    created_at=relative_to_unix(row.get("when")),
                    is_reply=is_reply,
                    parent_id=parent,
                    mine=bool(own_handle) and author.casefold() == own_handle.casefold(),
                )
            )
        return comments

    async def _expand_replies(self, page, rounds: int = 3) -> None:
        """Open the collapsed reply threads ("1 phản hồi", "Xem tất cả 3 phản hồi", "View 2 replies").

        The toggle is a plain span (no button role), so it is found by its words."""
        pattern = re.compile(r"^(?:Xem(?: tất cả| thêm)? )?\d+ (?:phản hồi|câu trả lời)$|^View(?: all| more)? \d+ repl", re.IGNORECASE)
        done: set[str] = set()
        for _ in range(rounds):
            toggles = page.get_by_text(pattern)
            clicked = 0
            for index in range(min(await toggles.count(), 12)):
                toggle = toggles.nth(index)
                try:
                    if not await toggle.is_visible():
                        continue
                    key = await toggle.evaluate("e => { const r = e.getBoundingClientRect(); return e.innerText + '@' + Math.round(r.top + scrollY); }")
                    if key in done:
                        continue
                    done.add(key)
                    await click_like_person(page, toggle)
                    clicked += 1
                    await pause(0.8, 1.4)
                except Exception:
                    continue
            if not clicked:
                return

    async def _reply_box(self, page, reply_to: Comment):
        articles = page.locator('div[role="article"]')
        target = None
        for index in range(min(await articles.count(), 80)):
            article = articles.nth(index)
            try:
                href = await article.locator('a[href*="comment_id="]').first.get_attribute("href", timeout=1000)
            except Exception:
                href = ""
            cid, reply_cid = comment_id_from_href(href or "")
            if reply_to.id in {cid, reply_cid}:
                target = article
                break
        if target is None:
            raise CommentUnavailable("Không tìm thấy bình luận cần trả lời (có thể đã bị xóa hoặc bị ẩn).")
        button = None
        for word in REPLY_WORDS:
            candidate = target.locator(f'div[role="button"]:text-is("{word}"), span[role="button"]:text-is("{word}")').first
            if await candidate.count() and await candidate.is_visible():
                button = candidate
                break
        if button is None:
            raise CommentUnavailable("Không thấy nút Trả lời của bình luận này.")
        await button.scroll_into_view_if_needed(timeout=5000)
        await pause(0.4, 1.0)
        await button.click(timeout=6000)
        await pause(0.8, 1.5)
        box = await first_visible(page, REPLY_TEXTBOX, timeout=6)
        if box is None:
            raise CommentUnavailable("Bấm Trả lời nhưng không thấy ô nhập.")
        return box

    async def send(self, page, post_url: str, text: str, *, reply_to: Comment | None = None, on_submit: SubmitHook | None = None) -> SendOutcome:
        await self._open(page, post_url)
        box = await self._reply_box(page, reply_to) if reply_to else await first_visible(page, TEXTBOX, timeout=10)
        if box is None:
            raise CommentUnavailable("Không thấy ô bình luận Facebook (bài có thể đã tắt bình luận).")
        await type_like_person(page, box, text)
        if not same_text(await editor_text(box), text[:20]):
            return SendOutcome("failed", error="Ô bình luận không nhận đủ nội dung đã gõ; chưa gửi.")
        probe = text.strip()[:24]
        watch = ResponseWatch(page, ("/api/graphql",), method="POST")
        try:
            await fire(on_submit)
            # Enter sends in Facebook's comment box; the arrow button is not always rendered.
            await box.press("Enter")
            answer = await watch.wait(lambda item: bool(created_comment_id(item.get("json"), probe, reply_to.id if reply_to else "")), 15)
            seen = answer is not None
            if not seen:
                await pause(1.5, 2.5)
                seen = await page.evaluate(
                    "(probe) => [...document.querySelectorAll('div[role=article] div[dir=auto]')].some(e => (e.innerText || '').includes(probe))",
                    probe,
                )
        finally:
            watch.close()
        if not seen:
            return SendOutcome("uncertain", error="Đã gửi nhưng chưa thấy bình luận hiện trên Facebook; hãy kiểm tra trước khi gửi lại.")
        cid = created_comment_id(answer.get("json"), probe, reply_to.id if reply_to else "") if answer else ""
        return SendOutcome("ok", comment_id=cid, url=normalize_post_url(self.platform, post_url))
