"""Instagram comments on posts and reels (instagram.com), as checked on the live site in December 2026.

The post page has a textarea labelled "Bình luận…" / "Add a comment…" and a "Đăng" / "Post" button. A comment's
permalink is ``/p/<code>/c/<comment id>/``; that is where ids are read from. Sending waits for the answer to the
comment request (``/comments/…/add/`` or the GraphQL mutation), which carries the new comment's id.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, quote, unquote_plus, urlencode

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
    json_walk,
    normalize_post_url,
    pause,
    same_text,
    type_like_person,
)

BASE = "https://www.instagram.com"
TEXTAREA = (
    'textarea[aria-label^="Bình luận"]',
    'textarea[placeholder^="Bình luận"]',
    'textarea[aria-label^="Add a comment"]',
    'textarea[placeholder^="Add a comment"]',
    "form textarea",
)
POST_WORDS = ("Đăng", "Post")
REPLY_WORDS = ("Trả lời", "Reply")
RESERVED = {"reels", "explore", "direct", "accounts", "stories", "p", "reel", "tv", "about", "legal", "web", "emails"}
POST_CODE = re.compile(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]{5,})")

READ_JS = r"""(limit) => {
  // A comment's time is a link to its permalink (/p/<code>/c/<id>/, a reply /c/<parent>/r/<id>/). Its text is the
  // first span, going up from that link, that is not the user name, the time or a button word.
  const ui = /^(trả lời|reply|thích|like|xem bản dịch|see translation|\d+ lượt thích|\d+ likes?|đã chỉnh sửa|edited|tác giả|author)$/i;
  const out = [];
  const seen = new Set();
  for (const link of document.querySelectorAll('a[href*="/c/"]')) {
    const m = (link.getAttribute('href') || '').match(/\/c\/(\d+)(?:\/r\/(\d+))?/);
    const time = link.querySelector('time');
    if (!m || !time) continue;
    const id = m[2] || m[1];
    if (seen.has(id)) continue;
    const when = (link.innerText || '').trim();
    let box = link.parentElement;
    for (let i = 0; i < 10 && box; i++, box = box.parentElement) {
      const user = [...box.querySelectorAll('a[href^="/"]')].map(a => (a.innerText || '').trim()).find(t => t && t !== when);
      if (!user) continue;
      const text = [...box.querySelectorAll('span[dir="auto"]')].map(s => (s.innerText || '').trim())
        .find(t => t && t !== user && t !== when && !ui.test(t));
      if (text) {
        seen.add(id);
        // A reply sits in a nested list under its parent (its link no longer says /r/ since late 2026).
        out.push({id, parent: m[2] ? m[1] : '', nested: !!link.closest('ul'), user, text, when: time.getAttribute('datetime') || ''});
        break;
      }
    }
    if (out.length >= limit) break;
  }
  return out;
}"""


def _blocked_url(url: str) -> str:
    lowered = str(url or "").lower()
    if "/accounts/login" in lowered:
        return "login"
    if "/challenge" in lowered or "/checkpoint" in lowered:
        return "verification"
    if "/accounts/suspended" in lowered or "/accounts/disabled" in lowered:
        return "restricted"
    return ""


def post_code(url: str) -> str:
    match = POST_CODE.search(str(url or ""))
    return match.group(1) if match else ""


def iso_to_unix(value: str) -> int:
    from datetime import datetime

    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


class InstagramCommenter(CommentAdapter):
    platform = "instagram"
    label = "Instagram"

    async def _check(self, page) -> None:
        kind = _blocked_url(page.url)
        if kind:
            raise CommentBlocked(kind, "Instagram đang yêu cầu đăng nhập hoặc xác minh tài khoản; hãy mở hồ sơ và xử lý.")
        if await page.locator('input[name="username"]').count():
            raise CommentBlocked("login", "Instagram đã hết phiên đăng nhập.")
        await check_captcha(page)

    async def own_account(self, page) -> OwnAccount:
        await goto(page, f"{BASE}/", wait=4)
        await self._check(page)
        handles = await page.evaluate(
            """() => [...document.querySelectorAll('a[href^="/"]')].map(a => a.getAttribute('href')).filter(h => /^\\/[A-Za-z0-9._]+\\/$/.test(h))"""
        )
        counts: dict[str, int] = {}
        for href in handles:
            name = href.strip("/")
            if name.lower() not in RESERVED:
                counts[name] = counts.get(name, 0) + 1
        if not counts:
            raise CommentBlocked("login", "Không xác định được tài khoản Instagram đang đăng nhập.")
        handle = max(counts, key=counts.get)
        return OwnAccount(profile_url=f"{BASE}/{handle}/", handle=handle, name=handle)

    async def list_posts(self, page, profile_url: str, limit: int = 10) -> list[Post]:
        url = normalize_post_url(self.platform, profile_url)
        await goto(page, url, wait=4)
        await self._check(page)
        return await self._grid_posts(page, limit)

    async def _grid_posts(self, page, limit: int) -> list[Post]:
        links = await page.evaluate(
            """() => [...new Set([...document.querySelectorAll('a[href*="/p/"], a[href*="/reel/"]')].map(a => a.href.split('?')[0]))]"""
        )
        posts: list[Post] = []
        for link in links:
            code = post_code(link)
            if code and all(post.id != code for post in posts):
                posts.append(Post(url=f"{BASE}/p/{code}/", id=code))
        return posts[:limit]

    async def search_posts(self, page, keyword: str, limit: int = 10) -> list[Post]:
        tag = re.sub(r"[^\w]", "", keyword.strip().lstrip("#"))
        if not tag:
            raise NotSupported("Instagram chỉ tìm được theo hashtag (một từ, không dấu cách).")
        await goto(page, f"{BASE}/explore/tags/{quote(tag)}/", wait=5)
        await self._check(page)
        return await self._grid_posts(page, limit)

    async def _open(self, page, post_url: str) -> str:
        url = normalize_post_url(self.platform, post_url)
        code = post_code(url)
        if not code:
            raise CommentUnavailable("Link Instagram không phải link bài đăng.")
        # Always the post page: /reel/<code>/ now opens the scrolling Reels viewer, which has no comment box.
        await goto(page, f"{BASE}/p/{code}/", wait=4)
        await self._check(page)
        if not post_code(page.url):
            raise CommentUnavailable("Bài Instagram không còn hoặc không xem được.")
        return code

    async def post_text(self, page) -> str:
        try:
            return str(await page.evaluate("() => (document.querySelector('h1') || {}).innerText || ''") or "").strip()
        except Exception:
            return ""

    async def read_comments(self, page, post_url: str, limit: int = 30, own_handle: str = "") -> list[Comment]:
        code = await self._open(page, post_url)
        await pause(1.0, 2.0)
        await self._expand_replies(page)
        rows = await page.evaluate(READ_JS, limit)
        comments = []
        last_top = ""
        for row in rows:
            text = str(row.get("text") or "").strip()
            user = str(row.get("user") or "")
            if not row.get("id") or not text:
                continue
            is_reply = bool(row.get("parent")) or bool(row.get("nested"))
            parent = str(row.get("parent") or "") or (last_top if is_reply else "")
            if not is_reply:
                last_top = str(row["id"])
            comments.append(
                Comment(
                    id=str(row["id"]),
                    post_url=f"{BASE}/p/{code}/",
                    text=text,
                    author=user,
                    author_id=user,
                    created_at=iso_to_unix(row.get("when")),
                    is_reply=is_reply,
                    parent_id=parent,
                    mine=bool(own_handle) and user.casefold() == own_handle.casefold(),
                )
            )
        return comments

    async def _expand_replies(self, page, rounds: int = 3) -> None:
        """Open collapsed reply threads ("Xem tất cả 1 phản hồi", "Xem câu trả lời (2)", "View all 2 replies")."""
        pattern = re.compile(r"^(?:—+\s*)?(?:Xem(?: tất cả)?(?: \d+)? (?:câu trả lời|phản hồi)|View(?: all)?(?: \d+)? repl)", re.IGNORECASE)
        for _ in range(rounds):
            toggles = page.get_by_text(pattern)
            clicked = 0
            for index in range(min(await toggles.count(), 10)):
                toggle = toggles.nth(index)
                try:
                    if await toggle.is_visible():
                        await click_like_person(page, toggle)
                        clicked += 1
                        await pause(0.8, 1.4)
                except Exception:
                    continue
            if not clicked:
                return

    async def _click_reply(self, page, reply_to: Comment) -> None:
        link = page.locator(f'a[href*="/c/{reply_to.id}"]').first
        if not await link.count():
            raise CommentUnavailable("Không tìm thấy bình luận cần trả lời (có thể đã bị xóa).")
        box = link
        for _ in range(10):
            box = box.locator("xpath=..")
            for word in REPLY_WORDS:
                # "Trả lời" is a plain span under the comment (no button role).
                button = box.get_by_text(word, exact=True).first
                if await button.count() and await button.is_visible():
                    await pause(0.4, 1.0)
                    await click_like_person(page, button)
                    await pause(0.6, 1.2)
                    return
        raise CommentUnavailable("Không thấy nút Trả lời của bình luận này.")

    async def send(self, page, post_url: str, text: str, *, reply_to: Comment | None = None, on_submit: SubmitHook | None = None) -> SendOutcome:
        code = await self._open(page, post_url)
        if reply_to:
            await self._click_reply(page, reply_to)
        box = await first_visible(page, TEXTAREA, timeout=10)
        if box is None:
            raise CommentUnavailable("Không thấy ô bình luận Instagram (bài có thể đã tắt bình luận).")
        await type_like_person(page, box, text)
        if not same_text(await editor_text(box), text[:20]):
            return SendOutcome("failed", error="Ô bình luận không nhận đủ nội dung đã gõ; chưa gửi.")
        form = box.locator("xpath=ancestor::form[1]")
        button = None
        for word in POST_WORDS:
            candidate = form.locator(f'div[role="button"]:text-is("{word}"), button:text-is("{word}")').first
            if await candidate.count() and await candidate.is_visible():
                button = candidate
                break
        parent = {"sent": False}
        fixer = None
        if reply_to:
            fixer = _ReplyIdFixer(reply_to.id, parent)
            await page.route("**/api/graphql**", fixer.handle)
        watch = ResponseWatch(page, ("/comments/", "/api/graphql"), method="POST")
        try:
            await fire(on_submit)
            if button is not None:
                await click_like_person(page, button)
            else:
                await box.press("Enter")
            answer = await watch.wait(lambda item: _comment_answer(item) is not None, 20)
        finally:
            watch.close()
            if fixer is not None:
                try:
                    await page.unroute("**/api/graphql**", fixer.handle)
                except Exception:
                    pass
        if answer is None:
            return SendOutcome("uncertain", error="Đã bấm Đăng nhưng Instagram không trả lời; hãy kiểm tra bài trước khi gửi lại.")
        ok, cid, message = _comment_answer(answer)
        if ok and reply_to and not parent["sent"]:
            return SendOutcome(
                "uncertain",
                comment_id=cid,
                error="Instagram đã đăng nhưng không chắc là trả lời của đúng bình luận; hãy kiểm tra trên bài.",
            )
        if ok:
            return SendOutcome("ok", comment_id=cid, url=f"{BASE}/p/{code}/" + (f"c/{cid}/" if cid else ""))
        if "checkpoint" in message.lower() or "challenge" in message.lower():
            raise CommentBlocked("verification", f"Instagram yêu cầu xác minh: {message}")
        return SendOutcome("failed", error=f"Instagram từ chối bình luận: {message or 'không rõ lý do'}")


_REPLY_ID = re.compile(r'("replied_to_comment_id"\s*:\s*)"?(\d+)"?')


def fix_reply_variables(variables: str, parent_id: str) -> tuple[str, bool]:
    """``variables`` with the exact parent id, and whether it now names that parent.

    Instagram's web app writes ``replied_to_comment_id`` as a JavaScript number. Comment ids are larger than 2^53,
    so the number is rounded (seen live: 18139274740665022 was sent as 18139274740665024) and the server, finding
    no such comment, posts a plain comment instead of a reply. The digits are put back exactly as the page meant.
    """
    if not parent_id.isdigit():
        return variables, False
    match = _REPLY_ID.search(variables)
    if not match:
        return variables, False
    return _REPLY_ID.sub(lambda m: m.group(1) + parent_id, variables, count=1), True


class _ReplyIdFixer:
    def __init__(self, parent_id: str, state: dict):
        self.parent_id = parent_id
        self.state = state

    async def handle(self, route) -> None:
        request = route.request
        try:
            body = request.post_data or ""
        except Exception:
            body = ""
        if request.method != "POST" or "replied_to_comment_id" not in unquote_plus(body):
            await route.fallback()
            return
        fields = parse_qsl(body, keep_blank_values=True)
        rewritten = []
        named = False
        for key, value in fields:
            if key == "variables":
                value, named = fix_reply_variables(value, self.parent_id)
            rewritten.append((key, value))
        self.state["sent"] = self.state["sent"] or named
        await route.fallback(post_data=urlencode(rewritten))


def _comment_answer(item: dict) -> tuple[bool, str, str] | None:
    """(ok, comment id, message) when ``item`` is the answer to a create-comment request, else None."""
    payload = item.get("json")
    if not isinstance(payload, dict):
        return None
    url = item.get("url", "")
    if "/comments/" in url and "/add" in url:
        status = str(payload.get("status") or "").lower()
        cid = str(payload.get("id") or (payload.get("comment") or {}).get("pk") or "")
        return (status == "ok" or bool(cid)) and item["status"] < 400, cid, str(payload.get("message") or "")
    for node in json_walk(payload):
        # Seen live (Dec 2026): {"data": {"xig_comment_create": {"__typename": "XIGCommentCreateMutationSuccessResponse",
        # "comment": {"pk": "181…", "text": …}}}}. The older names are kept for other rollouts.
        for key in ("xig_comment_create", "xdt_api__v1__media__media_id__comment", "comment_create", "xdt_comment_create"):
            if key in node and isinstance(node[key], dict):
                created = node[key]
                comment = created.get("comment") if isinstance(created.get("comment"), dict) else created
                cid = str(comment.get("pk") or comment.get("id") or "")
                if not cid and "Fail" in str(created.get("__typename") or ""):
                    return False, "", str(created.get("message") or created.get("__typename"))
                return bool(cid), cid, ""
    if payload.get("status") == "fail" and "comment" in str(payload.get("message") or "").lower():
        return False, "", str(payload.get("message") or "")
    return None
