"""Delete a post Relay published, from the account's own browser.

Fails closed: the page must still be the requested post, exactly one menu and one delete entry must be found,
and success is only reported when the platform confirms it. Deleting is never retried automatically.
"""
from __future__ import annotations

import re
import time
from urllib.parse import parse_qs, urlsplit

from profile_automation.uploaders.facebook_uploader import FACEBOOK_CHECKPOINT_MESSAGE, reel_created_at
from profile_automation.uploaders.instagram_uploader import instagram_json, instagram_page_problem, instagram_post_url
from profile_automation.uploaders.threads_uploader import threads_page_problem, threads_post_url
from profile_automation.uploaders.x_uploader import x_page_problem
from services.browser import async_wait

REMOVABLE_PLATFORMS = ("tiktok", "youtube", "facebook", "x", "instagram", "threads")
MENU_SECONDS = 30
CONFIRM_SECONDS = 45

IG_MENU_RE = re.compile(r"^(More options|Tùy chọn khác|Tuỳ chọn khác|Lựa chọn khác|更多选项|更多選項)$", re.I)
IG_DELETE_RE = re.compile(r"^\s*(Delete|Xóa|Xoá|删除|刪除)\s*$", re.I)
IG_GONE_RE = re.compile(
    r"(Post deleted|Đã xóa bài viết|Đã xoá bài viết|isn.t available|không khả dụng|无法访问此页面)", re.I
)

THREADS_GONE_RE = re.compile(r"(Post deleted|Đã xóa bài viết|Đã xoá bài viết|Đã xóa thread)", re.I)

FB_MENU_RE = re.compile(
    r"^((Actions for this post|Hành động (đối )?với bài viết này)( .*)?|More|Menu|Xem thêm)$", re.I
)
# The reel viewer's menu has its own name, and the next reels are already rendered below the screen.
FB_REEL_MENU_RE = re.compile(r"^(Lựa chọn khác|More options|More|Menu)$", re.I)
_ON_SCREEN_JS = """node => { const box = node.getBoundingClientRect(); const x = box.x + box.width / 2,
    y = box.y + box.height / 2; return x >= 0 && y >= 0 && x <= window.innerWidth && y <= window.innerHeight; }"""
FB_DELETE_RE = re.compile(
    r"(Move to (trash|Recycle bin)|(Chuyển|Di chuyển) vào thùng rác|Delete (post|reel|video|photo)"
    r"|(Xóa|Xoá) (bài viết|thước phim|video|ảnh)|^\s*(Delete|Xóa|Xoá)\s*$)", re.I
)
FB_CONFIRM_RE = re.compile(r"^\s*(Move|Delete|Chuyển|Di chuyển|Xóa|Xoá)\s*$", re.I)
FB_GONE_RE = re.compile(
    r"(Moved to (your )?(trash|Recycle bin)|Đã chuyển vào thùng rác|content isn.t available|"
    r"không xem được nội dung này|Trang này hiện không hiển thị|This page isn.t available|"
    r"nội dung này (hiện )?không (hiển thị|khả dụng))", re.I
)

X_POST_RE = re.compile(r"^/(?:[A-Za-z0-9_]+|i/web)/status/(\d+)/?$")
X_GONE_RE = re.compile(r"(this page doesn.t exist|trang này không tồn tại|此页面不存在|頁面不存在)", re.I)

YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_EDIT = "https://studio.youtube.com/video/{}/edit"
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}

TIKTOK_STUDIO_POSTS = "https://www.tiktok.com/tiktokstudio/content"
TIKTOK_POST_RE = re.compile(r"^/@[^/]*/video/(\d{10,})/?$")
TIKTOK_ROW = '[data-tt="components_RowLayout_FlexRow"]'
TIKTOK_LIST_SECONDS = 90
# Studio's list scrolls inside its own box, not with the page.
_SCROLL_LIST_JS = """node => { for (let box = node.parentElement; box; box = box.parentElement)
    if (box.scrollHeight > box.clientHeight) box.scrollTop = box.scrollHeight; }"""


class PostRemovalError(RuntimeError):
    pass


def facebook_post_key(url: str) -> str:
    """The id that names one Facebook post in its address, or "" when this is not a post's address."""
    parsed = urlsplit(str(url or ""))
    if parsed.scheme != "https" or parsed.netloc not in {"facebook.com", "www.facebook.com"}:
        return ""
    match = re.search(r"/(?:reel|posts|videos)/(\d+|pfbid[A-Za-z0-9]+)/?$", parsed.path)
    if match:
        return match[1]
    query = parse_qs(parsed.query)
    for name in ("story_fbid", "fbid"):
        value = query.get(name, [""])[0]
        if re.fullmatch(r"\d+|pfbid[A-Za-z0-9]+", value):
            return value
    return ""


def youtube_video_id(url: str) -> str:
    parsed = urlsplit(str(url or ""))
    if parsed.scheme != "https":
        return ""
    if parsed.netloc == "youtu.be":
        found = parsed.path.strip("/")
    elif parsed.netloc in YOUTUBE_HOSTS and parsed.path == "/watch":
        found = parse_qs(parsed.query).get("v", [""])[0]
    elif parsed.netloc in YOUTUBE_HOSTS and parsed.path.startswith("/shorts/"):
        found = parsed.path[len("/shorts/"):].strip("/")
    else:
        return ""
    return found if YOUTUBE_ID_RE.match(found) else ""


def post_key(platform: str, url: str) -> str:
    if platform == "youtube":
        return youtube_video_id(url)
    if platform == "facebook":
        return facebook_post_key(url)
    if platform == "instagram":
        normalized = instagram_post_url(url)
        return normalized.rstrip("/").rsplit("/", 1)[-1] if normalized else ""
    if platform == "threads":
        return threads_post_url(url).rsplit("/", 1)[-1]
    parsed = urlsplit(str(url or ""))
    if platform == "x" and parsed.scheme == "https" and parsed.netloc in {"x.com", "www.x.com", "twitter.com"}:
        match = X_POST_RE.match(parsed.path)
        return match[1] if match else ""
    if platform == "tiktok" and parsed.scheme == "https" and parsed.netloc in {"tiktok.com", "www.tiktok.com"}:
        match = TIKTOK_POST_RE.match(parsed.path)
        return match[1] if match else ""
    return ""


async def _visible(locator, on_screen: bool = False) -> list:
    found = []
    for index in range(await locator.count()):
        item = locator.nth(index)
        try:
            if await item.is_visible() and (not on_screen or await item.evaluate(_ON_SCREEN_JS)):
                found.append(item)
        except Exception:
            continue
    return found


async def _one(locator_of, what: str, timeout: float = MENU_SECONDS, on_screen: bool = False):
    """The only visible match; two or more means the layout is not the expected one, so nothing is clicked."""
    deadline = time.monotonic() + timeout
    while True:
        found = await _visible(locator_of(), on_screen)
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            raise PostRemovalError(f"Thấy nhiều {what} trên trang; dừng lại để không xoá nhầm bài.")
        if time.monotonic() >= deadline:
            raise PostRemovalError(f"Không tìm thấy {what}. Hãy mở bài và xoá tay.")
        await async_wait.sleep(0.5)


async def _body_text(page) -> str:
    try:
        return await page.locator("body").inner_text(timeout=3000)
    except Exception:
        return ""


async def _wait_gone(page, pattern: re.Pattern, confirmed=lambda: False, timeout: float = 0) -> None:
    deadline = time.monotonic() + (timeout or CONFIRM_SECONDS)
    while time.monotonic() < deadline:
        if confirmed() or pattern.search(await _body_text(page)):
            return
        await async_wait.sleep(1.0)
    raise PostRemovalError(
        "Đã bấm xoá nhưng nền tảng không xác nhận. Hãy mở bài kiểm tra trước khi bấm xoá lại."
    )


async def remove_instagram_post(page, url: str) -> None:
    key = post_key("instagram", url)
    if not key:
        raise PostRemovalError("Link bài Instagram không hợp lệ.")
    await page.goto(f"https://www.instagram.com/p/{key}/", wait_until="domcontentloaded", timeout=60000)
    problem = instagram_page_problem(page.url)
    if problem:
        raise PostRemovalError(problem)
    state = {"deleted": False}

    async def on_response(response) -> None:
        if "/delete/" not in str(response.url or "") or response.request.method != "POST":
            return
        try:
            state["deleted"] = bool((instagram_json(await response.text()) or {}).get("did_delete"))
        except Exception:
            pass

    page.on("response", on_response)
    icon = await _one(
        lambda: page.locator("main svg[aria-label]").and_(page.get_by_label(IG_MENU_RE)), "nút ba chấm của bài"
    )
    if key not in page.url:
        raise PostRemovalError("Trang đã chuyển sang bài khác; dừng lại để không xoá nhầm.")
    await icon.click()
    dialog = page.locator('div[role="dialog"]')
    # Only the author's menu has Delete; on someone else's post this stops here.
    first = await _one(lambda: dialog.get_by_role("button", name=IG_DELETE_RE), "mục Xoá (bài có phải của tài khoản này?)")
    await first.click()
    await async_wait.sleep(1.0)
    confirm = await _one(lambda: dialog.get_by_role("button", name=IG_DELETE_RE), "nút xác nhận xoá")
    await confirm.click()
    await _wait_gone(page, IG_GONE_RE, lambda: state["deleted"])


async def remove_facebook_post(page, url: str, posted_after: float = 0) -> None:
    key = post_key("facebook", url)
    if not key:
        raise PostRemovalError("Link bài Facebook không hợp lệ.")
    response = await page.goto(url, wait_until="domcontentloaded", timeout=60000)
    if "/checkpoint/" in page.url:
        raise PostRemovalError(FACEBOOK_CHECKPOINT_MESSAGE)
    if "/login" in page.url:
        raise PostRemovalError("Facebook chưa đăng nhập. Mở trình duyệt của hồ sơ, đăng nhập rồi thử lại.")
    if posted_after and response and "/reel/" in urlsplit(url).path:
        # Relay used to record an older reel's link for some uploads; deleting by it would remove the wrong post.
        created = reel_created_at(await response.text(), key)
        if created and created < posted_after - 120:
            raise PostRemovalError(
                "Link Relay lưu là của một Reel cũ hơn, không phải bài này, nên không xoá. Hãy xoá tay trên Facebook."
            )
    await async_wait.sleep(3.0)

    is_reel = "/reel/" in urlsplit(page.url).path
    if is_reel:
        def menu_buttons():
            return page.locator('div[role="main"]').get_by_role("button", name=FB_REEL_MENU_RE)
    else:
        # A permalink often opens the post in a dialog over the feed; then the feed's own menus must not count.
        dialogs = page.locator('div[role="dialog"]').filter(has=page.get_by_role("button", name=FB_MENU_RE))
        scope = dialogs.last if await dialogs.count() else page.locator('div[role="main"]')

        def menu_buttons():
            return scope.get_by_role("button", name=FB_MENU_RE)

    button = await _one(menu_buttons, "nút ba chấm của bài", on_screen=is_reel)
    if key not in page.url:
        raise PostRemovalError("Trang đã chuyển sang bài khác; dừng lại để không xoá nhầm.")
    await button.click()
    entry = await _one(
        lambda: page.get_by_role("menuitem").filter(has_text=FB_DELETE_RE), "mục xoá (bài có phải của tài khoản này?)"
    )
    await entry.click()
    confirm = await _one(
        lambda: page.locator('div[role="dialog"]').get_by_role("button", name=FB_CONFIRM_RE), "nút xác nhận xoá"
    )
    await confirm.click()
    try:
        await _wait_gone(page, FB_GONE_RE, timeout=15)
    except PostRemovalError:
        # Facebook often just returns to the feed without saying anything; ask for the post again.
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await _wait_gone(page, FB_GONE_RE)


async def remove_threads_post(page, url: str) -> None:
    key = post_key("threads", url)
    if not key:
        raise PostRemovalError("Link bài Threads không hợp lệ.")
    address = threads_post_url(url)
    await page.goto(address, wait_until="domcontentloaded", timeout=60000)
    problem = threads_page_problem(page.url)
    if problem:
        raise PostRemovalError(problem)
    state = {"deleted": False}

    async def on_response(response) -> None:
        if "/graphql" not in str(response.url or "") or response.request.method != "POST":
            return
        try:
            if "Delete" in str(response.request.headers.get("x-fb-friendly-name") or ""):
                state["deleted"] = state["deleted"] or '"did_delete":true' in (await response.text()).replace(" ", "")
        except Exception:
            pass

    page.on("response", on_response)
    # A reply's page also shows the post above it, so the menu must come from the block that links to this post.
    block = page.locator("[data-pressable-container]").filter(has=page.locator(f'a[href*="/post/{key}"] time'))
    # A post with replies also has a "Sort" menu in the same block; that one is labelled, the three dots are not.
    dots = '[role="button"][aria-haspopup="menu"]:not([aria-label])'
    menu = await _one(lambda: block.locator(dots), "nút ba chấm của bài")
    if key not in page.url:
        raise PostRemovalError("Trang đã chuyển sang bài khác; dừng lại để không xoá nhầm.")
    await menu.click()
    # Only the author's menu has Delete; on someone else's post this stops here.
    entry = await _one(
        lambda: page.get_by_role("menuitem").filter(has_text=IG_DELETE_RE), "mục Xoá (bài có phải của tài khoản này?)"
    )
    await entry.click()
    confirm = await _one(
        lambda: page.locator('div[role="dialog"]').get_by_role("button", name=IG_DELETE_RE), "nút xác nhận xoá"
    )
    await confirm.click()
    try:
        await _wait_gone(page, THREADS_GONE_RE, lambda: state["deleted"], timeout=20)
    except PostRemovalError:
        # The address of a deleted post leads to the account's profile instead.
        await page.goto(address, wait_until="domcontentloaded", timeout=60000)
        await _wait_gone(page, THREADS_GONE_RE, lambda: "/@" in page.url and key not in page.url, timeout=20)


def _watch_delete(page, marker: str, accepted) -> dict:
    """Follow the platform's own answer to its delete call: ``accepted(payload)`` says whether it agreed."""
    state = {"deleted": False, "refused": ""}

    async def on_response(response) -> None:
        if marker not in urlsplit(str(response.url or "")).path or response.request.method != "POST":
            return
        try:
            payload = await response.json()
        except Exception:
            payload = None
        if response.status < 400 and isinstance(payload, dict) and accepted(payload):
            state["deleted"] = True
            return
        payload = payload if isinstance(payload, dict) else {}
        errors = payload.get("errors")
        first = errors[0] if isinstance(errors, list) and errors and isinstance(errors[0], dict) else {}
        first = first or (payload["error"] if isinstance(payload.get("error"), dict) else {})
        state["refused"] = str(first.get("message") or payload.get("status_msg") or f"HTTP {response.status}")[:150]

    page.on("response", on_response)
    return state


async def _wait_answer(state: dict, name: str, timeout: float) -> bool:
    """True once the platform agreed, False when it said nothing; a refusal is an error."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if state["deleted"]:
            return True
        if state["refused"]:
            raise PostRemovalError(f"{name} không cho xoá bài: {state['refused']}")
        await async_wait.sleep(0.5)
    return False


async def remove_x_post(page, url: str) -> None:
    key = post_key("x", url)
    if not key:
        raise PostRemovalError("Link bài X không hợp lệ.")
    address = f"https://x.com{urlsplit(url).path}"
    await page.goto(address, wait_until="domcontentloaded", timeout=60000)
    state = _watch_delete(
        page, "/DeleteTweet", lambda data: not data.get("errors") and "delete_tweet" in (data.get("data") or {})
    )
    # The page also shows the post above a reply and the replies below, so the menu must be the one of this post.
    post = page.locator('article[data-testid="tweet"]').filter(has=page.locator(f'a[href*="/status/{key}"] time'))
    try:
        menu = await _one(lambda: post.locator('[data-testid="caret"]'), "nút ba chấm của bài")
    except PostRemovalError as exc:
        # X moves a signed-out or locked account to another page only after a while.
        raise PostRemovalError(x_page_problem(page.url) or str(exc)) from None
    if key not in page.url:
        raise PostRemovalError(x_page_problem(page.url) or "Trang đã chuyển sang bài khác; dừng lại để không xoá nhầm.")
    await menu.click()
    # Only the author's menu has Delete; on someone else's post this stops here.
    entry = await _one(
        lambda: page.get_by_role("menuitem").filter(has_text=IG_DELETE_RE), "mục Xoá (bài có phải của tài khoản này?)"
    )
    await entry.click()
    confirm = await _one(lambda: page.locator('[data-testid="confirmationSheetConfirm"]'), "nút xác nhận xoá")
    await confirm.click()
    if not await _wait_answer(state, "X", 20):
        await page.goto(address, wait_until="domcontentloaded", timeout=60000)
        await _wait_gone(page, X_GONE_RE)


async def _tiktok_row(page, key: str):
    """The video's row in TikTok Studio's list, which loads older videos as it is scrolled."""
    row = page.locator(TIKTOK_ROW).filter(has=page.locator(f'a[href*="/video/{key}"]'))
    deadline = time.monotonic() + TIKTOK_LIST_SECONDS
    seen, still = "", 0
    while time.monotonic() < deadline:
        if "/login" in page.url:
            raise PostRemovalError("TikTok chưa đăng nhập. Mở trình duyệt của hồ sơ, đăng nhập rồi thử lại.")
        if await row.count():
            return row
        links = page.locator(f'{TIKTOK_ROW} a[href*="/video/"]')
        if await links.count():
            last = str(await links.last.get_attribute("href") or "")
            still = still + 1 if last == seen else 0
            seen = last
            if still >= 8:  # nothing older came for a while: this is the end of the list
                break
            await links.last.evaluate(_SCROLL_LIST_JS)
        await async_wait.sleep(1.0)
    raise PostRemovalError(
        "Không thấy video này trong TikTok Studio; có thể đã bị xoá, hoặc TikTok đang hiện CAPTCHA. Hãy mở hồ sơ kiểm tra."
    )


async def remove_tiktok_post(page, url: str) -> None:
    """TikTok only deletes from Studio's list of posts; a deleted video stays recoverable for 30 days there."""
    key = post_key("tiktok", url)
    if not key:
        raise PostRemovalError("Link video TikTok không hợp lệ.")
    await page.goto(TIKTOK_STUDIO_POSTS, wait_until="domcontentloaded", timeout=60000)
    row = await _tiktok_row(page, key)
    state = _watch_delete(page, "/creator/item/delete/", lambda data: data.get("status_code") == 0)
    # The other button in the row changes who can watch the video.
    menu = await _one(lambda: row.locator('[data-tt^="components_ActionCell"] button'), "nút ba chấm của video")
    await menu.click()
    entry = await _one(
        lambda: page.locator('span[data-tt^="components_ActionCell"]').filter(has_text=IG_DELETE_RE), "mục Xoá"
    )
    await entry.click()
    confirm = await _one(
        lambda: page.locator('div[role="dialog"]').get_by_role("button", name=IG_DELETE_RE), "nút xác nhận xoá"
    )
    await confirm.click()
    # A missing row alone proves nothing (the list may just not have loaded), so only TikTok's answer counts.
    if not await _wait_answer(state, "TikTok", CONFIRM_SECONDS):
        raise PostRemovalError("Đã bấm xoá nhưng TikTok không xác nhận. Hãy mở TikTok Studio kiểm tra trước khi xoá lại.")


async def remove_youtube_post(page, url: str) -> None:
    """YouTube deletes from Studio's page of the video, for good: there is no trash to restore it from."""
    key = post_key("youtube", url)
    if not key:
        raise PostRemovalError("Link video YouTube không hợp lệ.")
    await page.goto(YOUTUBE_EDIT.format(key), wait_until="domcontentloaded", timeout=60000)

    def check_page() -> None:
        if "accounts.google.com" in page.url:
            raise PostRemovalError("YouTube đang yêu cầu đăng nhập lại. Mở trình duyệt của hồ sơ, đăng nhập rồi thử lại.")
        if f"/video/{key}/" not in page.url:
            raise PostRemovalError("Trang đã chuyển sang chỗ khác; dừng lại để không xoá nhầm video.")

    try:
        menu = await _one(lambda: page.locator("ytcp-video-overflow-menu #overflow-menu-button"), "nút ba chấm của video")
    except PostRemovalError:
        check_page()
        raise
    check_page()
    state = _watch_delete(page, "/youtubei/v1/video/delete", lambda data: not data.get("error"))
    await menu.click()
    entry = await _one(lambda: page.locator('[role="menuitem"][test-id="VIDEO_DELETE"]'), "mục Xoá (video có phải của kênh này?)")
    await entry.click()
    dialog = page.locator('[role="dialog"]').filter(has=page.locator("#confirm-checkbox"))
    # The box itself sits under its own wrapper, which swallows a click; the label ticks it.
    agree = await _one(lambda: dialog.locator("label:has(#confirm-checkbox)"), "ô xác nhận xoá vĩnh viễn")
    await agree.click()
    confirm = await _one(
        lambda: dialog.locator('#confirm-button[aria-disabled="false"]'), "nút Xoá vĩnh viễn"
    )
    check_page()
    await confirm.click()
    if not await _wait_answer(state, "YouTube", CONFIRM_SECONDS):
        check_page()
        raise PostRemovalError(
            "Đã bấm xoá nhưng YouTube không xác nhận (có thể đang đòi nhập lại mật khẩu). "
            "Hãy mở YouTube Studio kiểm tra trước khi xoá lại."
        )


async def remove_post(page, platform: str, url: str, posted_after: float = 0) -> None:
    """``posted_after`` (Unix seconds, when known): the post cannot be older than this; 0 skips the check."""
    if platform == "facebook":
        await remove_facebook_post(page, url, posted_after)
    elif platform == "instagram":
        await remove_instagram_post(page, url)
    elif platform == "threads":
        await remove_threads_post(page, url)
    elif platform == "x":
        await remove_x_post(page, url)
    elif platform == "tiktok":
        await remove_tiktok_post(page, url)
    elif platform == "youtube":
        await remove_youtube_post(page, url)
    else:
        raise PostRemovalError("Relay chưa xoá được bài trên nền tảng này.")
