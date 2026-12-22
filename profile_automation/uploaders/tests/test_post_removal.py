"""Deleting posts on X, TikTok and YouTube, on pages laid out like the live ones (seen 2026-12-23)."""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from profile_automation.uploaders import post_removal
from profile_automation.uploaders.tests.browser_harness import Harness, browser_executable

X_ID, OTHER_X = "2135452274948518213", "2135452274948518999"
VIDEO, OLDER = "7722207734187461906", "7722207734187460001"
X_URL = f"https://x.com/me/status/{X_ID}"
TIKTOK_URL = f"https://www.tiktok.com/@/video/{VIDEO}"
STUDIO = "https://www.tiktok.com/tiktokstudio/content"


def x_page(delete="Delete"):
    article = """<article data-testid="tweet"><button data-testid="caret" onclick="menu('%s')">...</button>
      <a href="/me/status/%s"><time>now</time></a></article>"""
    entry = f'<div role="menuitem" onclick="ask()"><span>{delete}</span></div>' if delete else ""
    return "<!doctype html><meta charset=utf-8>" + article % (OTHER_X, OTHER_X) + article % (X_ID, X_ID) + """
<div id="m"></div><script>let id; const m = document.getElementById('m');
function menu(which) { id = which; m.innerHTML = `<div role="menu">""" + entry + """<div role="menuitem"><span>Edit</span></div></div>`; }
function ask() { m.innerHTML = '<div data-testid="confirmationSheetDialog"><button data-testid="confirmationSheetConfirm">Delete</button><button>Cancel</button></div>';
  m.querySelector('button').onclick = () => fetch('/i/api/graphql/abc/DeleteTweet', {method: 'POST', body: id}); }
</script>"""


# The wanted video only joins the list once it is scrolled, as older ones do.
STUDIO_PAGE = """<!doctype html><meta charset=utf-8><body><div id="list" style="height:200px;overflow:auto"></div><div id="m"></div><script>
const list = document.getElementById('list'), m = document.getElementById('m');
function add(id) { list.insertAdjacentHTML('beforeend', `<div data-tt="components_RowLayout_FlexRow" style="height:180px">
  <a href="/@me/video/${id}">v</a><div data-tt="components_ItemRow_FlexRow"><button data-tt="components_PrivacyCell_TUXButton">Mọi người</button></div>
  <div data-tt="components_ActionCell_FlexRow_6"><div aria-haspopup="true"><button onclick="menu('${id}')">...</button></div></div></div>`); }
function menu(id) { m.innerHTML = '<div data-tt="components_ActionCell_FlexRow"><span data-tt="components_ActionCell_TUXText">Tải về</span></div><div data-tt="components_ActionCell_FlexRow"><span data-tt="components_ActionCell_TUXText">Xóa</span></div>';
  m.lastChild.onclick = () => { m.innerHTML = '<div role="dialog"><h1>Xóa bài đăng?</h1><button>Xóa</button><button>Hủy</button></div>';
    m.querySelector('button').onclick = () => fetch('/tiktok/creator/item/delete/v1/', {method: 'POST', body: id}); }; }
add('%s'); add('7722207734187460002');
list.addEventListener('scroll', () => add('%s'), {once: true});
</script></body>""" % (OLDER, VIDEO)


YT_ID = "cjzTPQexOYc"
# The tick box is covered by its own wrapper, as on the live page: only its label can be clicked.
YOUTUBE_PAGE = """<!doctype html><meta charset=utf-8><div role="menuitem">Chi tiết</div>
<ytcp-video-overflow-menu><ytcp-icon-button id="overflow-menu-button" role="button" style="display:inline-block" onclick="menu()">...</ytcp-icon-button></ytcp-video-overflow-menu>
<div id="m"></div><script>const m = document.getElementById('m');
function menu() { m.innerHTML = '<div role="menuitem" test-id="VIDEO_DOWNLOAD">Tải xuống</div>ENTRY'; }
function ask() { m.innerHTML = `<div role="dialog"><label><span id="confirm-checkbox" style="position:relative;display:inline-block"><input type="checkbox" id="box"></span>Tôi hiểu</label>
  <ytcp-button id="cancel-button">Hủy</ytcp-button><ytcp-button id="confirm-button" aria-disabled="true">Xóa vĩnh viễn</ytcp-button></div>`;
  const ok = m.querySelector('#confirm-button');
  m.querySelector('#box').onchange = e => ok.setAttribute('aria-disabled', String(!e.target.checked));
  ok.onclick = () => { if (ok.getAttribute('aria-disabled') === 'false') fetch('/youtubei/v1/video/delete?alt=json', {method: 'POST', body: location.pathname.split('/')[2]}); }; }
</script>""".replace("ENTRY", '<div role="menuitem" test-id="VIDEO_DELETE" onclick="ask()">Xóa</div>')


class PostKeyTests(unittest.TestCase):
    def test_youtube_links(self):
        key = post_removal.post_key
        for url in (f"https://youtube.com/shorts/{YT_ID}", f"https://www.youtube.com/watch?v={YT_ID}&t=1", f"https://youtu.be/{YT_ID}"):
            self.assertEqual(key("youtube", url), YT_ID)
        for url in ("", "https://youtube.com/@me", f"https://evil.test/shorts/{YT_ID}", "https://youtube.com/shorts/short", f"http://youtu.be/{YT_ID}"):
            self.assertEqual(key("youtube", url), "")

    def test_only_a_posts_own_address_has_a_key(self):
        key = post_removal.post_key
        for url in (X_URL, X_URL + "?s=20", f"https://twitter.com/me/status/{X_ID}", f"https://x.com/i/web/status/{X_ID}"):
            self.assertEqual(key("x", url), X_ID)
        for url in ("", "https://x.com/me", f"https://evil.test/me/status/{X_ID}", f"http://x.com/me/status/{X_ID}"):
            self.assertEqual(key("x", url), "")
        self.assertEqual(key("tiktok", TIKTOK_URL), VIDEO)
        self.assertEqual(key("tiktok", f"https://www.tiktok.com/@me.vn/video/{VIDEO}?lang=vi"), VIDEO)
        for url in ("", STUDIO, f"https://evil.test/@me/video/{VIDEO}", "https://www.tiktok.com/@me/video/12"):
            self.assertEqual(key("tiktok", url), "")


@unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
class PostRemovalInBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for name, value in (("MENU_SECONDS", 2), ("CONFIRM_SECONDS", 2)):
            patcher = patch.object(post_removal, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.harness = Harness("profile_automation.uploaders.async_base")
        await self.harness.__aenter__()
        self.addAsyncCleanup(self.harness.__aexit__, None, None, None)
        self.deleted: list[str] = []
        self.x_page, self.studio = x_page(), STUDIO_PAGE
        self.x_answer = (200, {"data": {"delete_tweet": {"tweet_results": {}}}})
        self.tiktok_answer = (200, {"status_code": 0, "status_msg": ""})
        self.youtube, self.youtube_answer = YOUTUBE_PAGE, (200, {"responseContext": {}})

        async def handler(route, request):
            if request.method == "POST":
                self.deleted.append(request.post_data)
                status, body = (
                    self.x_answer if "DeleteTweet" in request.url
                    else self.youtube_answer if "youtubei" in request.url else self.tiktok_answer
                )
                await route.fulfill(status=status, content_type="application/json", body=json.dumps(body))
            else:
                body = self.x_page if "x.com" in request.url else self.youtube if "youtube.com" in request.url else self.studio
                await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)

        for site in ("https://x.com/**", "https://www.tiktok.com/**", "https://studio.youtube.com/**"):
            await self.harness.route(site, handler)
        self.page = await self.harness.context.new_page()

    async def test_x_deletes_the_linked_post_and_not_its_neighbour(self):
        await post_removal.remove_post(self.page, "x", X_URL)
        self.assertEqual(self.deleted, [X_ID])

    async def test_x_stops_on_a_post_without_a_delete_entry(self):
        self.x_page = x_page(delete="")
        with self.assertRaisesRegex(post_removal.PostRemovalError, "của tài khoản này"):
            await post_removal.remove_post(self.page, "x", X_URL)
        self.assertEqual(self.deleted, [])

    async def test_x_refusing_is_a_failure_with_its_reason(self):
        self.x_answer = (200, {"errors": [{"message": "Not allowed"}], "data": {}})
        with self.assertRaisesRegex(post_removal.PostRemovalError, "Not allowed"):
            await post_removal.remove_post(self.page, "x", X_URL)

    async def test_facebook_refuses_a_link_to_a_reel_older_than_the_post(self):
        async def reel(route, request):
            await route.fulfill(status=200, content_type="text/html; charset=utf-8", body='{"id":"55","creation_time":1785055568}')

        await self.harness.route("https://www.facebook.com/**", reel)
        with self.assertRaisesRegex(post_removal.PostRemovalError, "Reel cũ hơn"):
            await post_removal.remove_post(self.page, "facebook", "https://www.facebook.com/reel/55", 1797966379)

    async def test_tiktok_scrolls_to_the_video_and_deletes_only_it(self):
        await post_removal.remove_post(self.page, "tiktok", TIKTOK_URL)
        self.assertEqual(self.deleted, [VIDEO])

    async def test_tiktok_refusing_is_a_failure_with_its_reason(self):
        self.tiktok_answer = (200, {"status_code": 10, "status_msg": "Try later"})
        with self.assertRaisesRegex(post_removal.PostRemovalError, "Try later"):
            await post_removal.remove_post(self.page, "tiktok", TIKTOK_URL)

    async def test_tiktok_video_missing_from_the_list_deletes_nothing(self):
        self.studio = STUDIO_PAGE.replace(VIDEO, "7722207734187460003")
        with self.assertRaisesRegex(post_removal.PostRemovalError, "Không thấy video"):
            await post_removal.remove_post(self.page, "tiktok", TIKTOK_URL)
        self.assertEqual(self.deleted, [])

    async def test_youtube_ticks_the_box_and_deletes_the_linked_video(self):
        await post_removal.remove_post(self.page, "youtube", f"https://youtube.com/shorts/{YT_ID}")
        self.assertEqual(self.deleted, [YT_ID])

    async def test_youtube_refusing_is_a_failure_with_its_reason(self):
        self.youtube_answer = (403, {"error": {"code": 403, "message": "Reauth needed"}})
        with self.assertRaisesRegex(post_removal.PostRemovalError, "Reauth needed"):
            await post_removal.remove_post(self.page, "youtube", f"https://youtube.com/shorts/{YT_ID}")

    async def test_youtube_stops_on_a_video_without_a_delete_entry(self):
        self.youtube = YOUTUBE_PAGE.replace("VIDEO_DELETE", "VIDEO_PROMOTE")
        with self.assertRaisesRegex(post_removal.PostRemovalError, "của kênh này"):
            await post_removal.remove_post(self.page, "youtube", f"https://youtube.com/shorts/{YT_ID}")
        self.assertEqual(self.deleted, [])


if __name__ == "__main__":
    unittest.main()
