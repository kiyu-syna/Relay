"""Delete a post Relay published, from the account's own browser (Facebook, Instagram and Threads).

Fails closed: the page must still be the requested post, exactly one menu and one delete entry must be found,
and success is only reported when the platform confirms it. Deleting is never retried automatically.
"""
from __future__ import annotations

import re
import time
from urllib.parse import parse_qs, urlsplit

from profile_automation.uploaders.facebook_uploader import FACEBOOK_CHECKPOINT_MESSAGE
from profile_automation.uploaders.instagram_uploader import instagram_json, instagram_page_problem, instagram_post_url
from profile_automation.uploaders.threads_uploader import threads_page_problem, threads_post_url
from services.browser import async_wait

REMOVABLE_PLATFORMS = ("facebook", "instagram", "threads")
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


def post_key(platform: str, url: str) -> str:
    if platform == "facebook":
        return facebook_post_key(url)
    if platform == "instagram":
        normalized = instagram_post_url(url)
        return normalized.rstrip("/").rsplit("/", 1)[-1] if normalized else ""
    if platform == "threads":
        return threads_post_url(url).rsplit("/", 1)[-1]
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


async def remove_facebook_post(page, url: str) -> None:
    key = post_key("facebook", url)
    if not key:
        raise PostRemovalError("Link bài Facebook không hợp lệ.")
    await page.goto(url, wait_until="domcontentloaded", timeout=60000)
    if "/checkpoint/" in page.url:
        raise PostRemovalError(FACEBOOK_CHECKPOINT_MESSAGE)
    if "/login" in page.url:
        raise PostRemovalError("Facebook chưa đăng nhập. Mở trình duyệt của hồ sơ, đăng nhập rồi thử lại.")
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


async def remove_post(page, platform: str, url: str) -> None:
    if platform == "facebook":
        await remove_facebook_post(page, url)
    elif platform == "instagram":
        await remove_instagram_post(page, url)
    elif platform == "threads":
        await remove_threads_post(page, url)
    else:
        raise PostRemovalError("Chỉ xoá được bài Facebook, Instagram và Threads.")
