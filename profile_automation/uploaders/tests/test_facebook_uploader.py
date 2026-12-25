import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.patchright_runtime import async_playwright

from profile_automation.uploaders import facebook_uploader as fb
from profile_automation.uploaders.base_uploader import POST_URL_KEY, UPLOAD_ERROR_KEY, UploadUnconfirmed
from profile_automation.uploaders.tests.browser_harness import Harness, browser_executable, fake_video
from profile_automation.watchers.douyin_video import DouyinVideo
from services.browser import live_view

MODULE = "profile_automation.uploaders.async_base"


class PageCase(unittest.IsolatedAsyncioTestCase):
    """A real headless Chrome with a page whose HTML the test supplies."""

    async def asyncSetUp(self):
        if not browser_executable():
            self.skipTest("needs Chrome or Edge installed")
        playwright = await async_playwright().start()
        self.addAsyncCleanup(playwright.stop)
        browser = await playwright.chromium.launch(executable_path=browser_executable(), headless=True)
        self.addAsyncCleanup(browser.close)
        self.page = await browser.new_page()

    async def show(self, html):
        await self.page.set_content(html)


class WaitTests(PageCase):
    async def test_an_enabled_next_button_confirms_the_reel_is_ready(self):
        await self.show('<div role="button" aria-label="Tiếp">Tiếp</div>')
        await fb._wait_for_reel_safe(self.page, timeout_seconds=2)

    async def test_a_disabled_next_button_does_not(self):
        await self.show('<div role="button" aria-label="Next" aria-disabled="true">Next</div>')
        with self.assertRaises(TimeoutError):
            await fb._wait_for_reel_safe(self.page, timeout_seconds=1.2)

    async def test_the_safe_verdict_with_a_usable_button_ends_the_upload_wait_without_a_100_percent_row(self):
        await self.show('<p>Your reel is safe to publish</p><div role="button" aria-label="Post">Post</div>')
        await fb._wait_for_upload_complete(self.page, timeout_seconds=2)

    async def test_the_copyright_verdict_with_a_usable_button_ends_the_upload_wait(self):
        await self.show(
            "<p>Bạn có thể bắt đầu rồi! Chúng tôi không phát hiện vấn đề nào về bản quyền.</p>"
            '<div role="button" aria-label="Đăng">Đăng</div>'
        )
        await fb._wait_for_upload_complete(self.page, timeout_seconds=2)

    async def test_the_100_percent_row_ends_the_upload_wait(self):
        await self.show('<div><span><i aria-label="Upload complete"></i></span>100%</div>')
        await fb._wait_for_upload_complete(self.page, timeout_seconds=2)

    async def test_a_hidden_100_percent_row_does_not(self):
        await self.show('<div style="display:none"><span><i aria-label="Upload complete"></i></span>100%</div>')
        with self.assertRaises(TimeoutError):
            await fb._wait_for_upload_complete(self.page, timeout_seconds=1.2)

    async def test_the_upload_wait_reports_progress_while_waiting(self):
        await self.show("<p>uploading</p>")
        seen = []
        with patch.object(fb.async_wait, "sleep", fb.async_wait.sleep):
            with self.assertRaises(TimeoutError):
                await fb._wait_for_upload_complete(self.page, timeout_seconds=1.2, on_progress=lambda *a: seen.append(a))
        self.assertEqual(seen, [(0, 1.2)])  # the first report comes at once, then every 30 seconds


class ClickTests(PageCase):
    async def test_the_later_text_clicks_its_button_ancestor(self):
        await self.show(
            '<div role="button" id="b" onclick="window.hit = (window.hit||0)+1"><span>Lúc khác</span></div>'
        )
        self.assertTrue(await fb._click_visible_text_button(self.page, ("Lúc khác",), timeout_ms=2000))
        self.assertEqual(await self.page.evaluate("window.hit", isolated_context=False), 1)

    async def test_a_disabled_button_is_not_clicked(self):
        await self.show('<div role="button" aria-disabled="true" onclick="window.hit=1"><span>Lúc khác</span></div>')
        self.assertFalse(await fb._click_visible_text_button(self.page, ("Lúc khác",), timeout_ms=600, required=False))
        self.assertIsNone(await self.page.evaluate("window.hit", isolated_context=False))

    async def test_a_missing_required_text_button_fails(self):
        await self.show("<p>nothing</p>")
        with self.assertRaisesRegex(TimeoutError, "Lúc khác"):
            await fb._click_visible_text_button(self.page, ("Lúc khác",), timeout_ms=300)

    async def test_an_optional_button_can_be_absent(self):
        await self.show("<p>nothing</p>")
        self.assertFalse(await fb._click_visible_text_button(self.page, ("Lúc khác",), timeout_ms=300, required=False))

    async def test_aria_button_picks_the_visible_enabled_one(self):
        await self.show(
            '<div role="button" aria-label="Đăng" aria-disabled="true" onclick="window.hit=\'off\'">a</div>'
            '<div role="button" aria-label="Đăng" style="display:none" onclick="window.hit=\'hidden\'">b</div>'
            '<div role="button" aria-label="Đăng" onclick="window.hit=\'on\'">c</div>'
        )
        await fb._click_aria_button(self.page, ("Đăng", "Post"), timeout_ms=2000)
        self.assertEqual(await self.page.evaluate("window.hit", isolated_context=False), "on")


class ConfirmationTests(PageCase):
    async def test_visible_success_text(self):
        await self.show("<p>View reel</p>")
        self.assertEqual(await fb._facebook_publish_confirmation_signal(self.page), 'text="View reel"')

    async def test_the_processing_toast(self):
        await self.show(
            '<div role="dialog"><div aria-label="Đăng"></div></div>'
            '<div role="alert">Bài viết của bạn đang được xử lý.</div>'
        )
        # "Bài viết của bạn đang được xử lý" is also a listed success text, so either signal is a confirmation.
        self.assertTrue(await fb._facebook_publish_confirmation_signal(self.page))

    async def test_a_toast_that_is_not_a_listed_text_is_read_from_the_alert(self):
        await self.show('<div role="dialog"><div aria-label="Post"></div></div><div role="alert">It was shared</div>')
        self.assertIn("toast=", await fb._facebook_publish_confirmation_signal(self.page))

    async def test_the_composer_closing_is_a_signal(self):
        await self.show('<div aria-label="Photo/video">main page</div>')
        self.assertEqual(
            await fb._facebook_publish_confirmation_signal(self.page), 'dialog_closed="composer dismissed"'
        )

    async def test_the_composer_still_open_is_not(self):
        await self.show('<div role="dialog"><div aria-label="Post"></div></div><div aria-label="Photo/video"></div>')
        self.assertEqual(await fb._facebook_publish_confirmation_signal(self.page), "")

    async def test_the_wait_polls_until_a_signal_appears(self):
        await self.show('<div role="dialog"><div aria-label="Post"></div></div>')
        await self.page.evaluate("setTimeout(() => document.body.insertAdjacentHTML('beforeend', '<p>Reel published</p>'), 700)")
        signal = await fb._wait_for_facebook_publish_confirmation(self.page, timeout_seconds=10)
        self.assertEqual(signal, 'text="Reel published"')

    async def test_the_wait_gives_up_with_an_empty_signal(self):
        await self.show('<div role="dialog"><div aria-label="Post"></div></div>')
        self.assertEqual(await fb._wait_for_facebook_publish_confirmation(self.page, timeout_seconds=0.3), "")


class CheckpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_locked_account_stops_the_wait_at_once(self):
        page = SimpleNamespace(
            url="https://www.facebook.com/checkpoint/828281030927956/",
            locator=lambda *_: None,
            get_by_text=lambda *a, **k: SimpleNamespace(or_=lambda other: other),
        )
        with self.assertRaisesRegex(RuntimeError, "khoá"):
            await fb._wait_for_upload_complete(page)
        with self.assertRaisesRegex(RuntimeError, "khoá"):
            await fb._wait_for_reel_safe(page)

    def test_a_normal_page_passes(self):
        fb._raise_if_checkpoint(SimpleNamespace(url="https://www.facebook.com/me"))


FAKE_ME = """<!doctype html><html><body>
<div id="main" aria-label="Photo/video" hidden></div>
<div role="button" aria-label="Photo/video" id="pick" onclick="document.getElementById('file').click()">Photo/video</div>
<input type="file" id="file" accept="video/*" hidden>
<div id="up" hidden><div><span><i aria-label="Upload complete"></i></span>100%</div></div>
<div id="nextbar" hidden><div role="button" aria-label="Next" id="next">Next</div></div>
<div id="captionstep" hidden>
  <div contenteditable="true" role="textbox" aria-placeholder="Describe your reel..." style="min-height:30px;border:1px solid"></div>
  <div role="button" aria-label="Post" id="post">Post</div>
</div>
<div id="toast" role="alert"></div>
<script>
  const $ = id => document.getElementById(id);
  $('file').addEventListener('change', () => { setTimeout(() => { $('up').hidden = false; $('nextbar').hidden = false; }, 400); });
  $('next').onclick = () => { $('nextbar').hidden = true; $('captionstep').hidden = false; };
  $('post').onclick = async () => {
    window.__caption = document.querySelector('[role=textbox]').innerText;
    $('captionstep').hidden = true;
    await fetch('/api/posted', {method: 'POST', body: window.__caption});
    $('toast').innerText = window.__toast || '';
  };
</script></body></html>"""

REELS_BEFORE = '<a href="/reel/111">a</a><a href="/reel/100">b</a>'
REELS_AFTER = '<a href="/reel/222">new</a>' + REELS_BEFORE


def reel_page(reel_id, created):
    """A reel's page: its own date after its id, then the next reel of the feed with another date."""
    return (f'<script type="application/json">{{"id":"{reel_id}","x":"{"-" * 900}","creation_time":{int(created)}}}'
            f'{"-" * 4000}{{"id":"888","creation_time":1}}</script>')


def video_with(desc="Xin chào #relay"):
    return DouyinVideo(
        aweme_id="999", share_url="", desc=desc, create_time=0, duration_ms=20000,
        like_count=0, play_count=0, author_uid="1", author_nickname="n",
    )


class FacebookUploaderInBrowserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        patcher = patch.object(live_view, "live_dir", return_value=Path(folder.name) / "live")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.profile = {"id": "1", "facebook": {"enabled": True}, "browser": {"provider": "local_chromium"}}
        self.posted = []

    async def serve(self, harness, *, toast="Your reel is being published", reels_after=REELS_AFTER, me=FAKE_ME, reels_before=REELS_BEFORE):
        state = {"posted": False}

        async def handler(route, request):
            url = request.url
            if url.endswith("/api/posted"):
                state["posted"] = True
                self.posted.append(request.post_data)
                await route.fulfill(status=200, body="{}")
            elif url.endswith("/reels"):
                body = reels_after if state["posted"] else reels_before
                await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=f"<body>{body}</body>")
            elif "/reel/" in url:
                reel_id = url.rsplit("/", 1)[-1]  # only 222 was made by this upload
                created = time.time() if reel_id == "222" else time.time() - 90 * 86400
                await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=reel_page(reel_id, created))
            else:
                page = me.replace("window.__toast || ''", repr(toast))
                await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=page)

        await harness.route("https://www.facebook.com/**", handler)

    @unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
    async def test_posts_the_reel_and_records_its_link(self):
        video = fake_video(self.dir)
        self.profile["_runtime_caption"] = "Mô tả thử #relay"
        with patch.object(fb, "REEL_LOOKUP_RELOAD_SECONDS", 1):
            async with Harness(MODULE) as harness:
                await self.serve(harness)
                ok = await fb.FacebookUploader().upload(video, video_with(), self.profile)
        self.assertTrue(ok)
        self.assertEqual(self.posted, ["Mô tả thử #relay"])  # exactly one post, with the caption
        self.assertEqual(self.profile[POST_URL_KEY], "https://www.facebook.com/reel/222")

    @unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
    async def test_an_old_reel_the_first_look_missed_is_not_taken_for_the_new_one(self):
        # Seen live: the list before posting came up short, so an old reel looked new and its link was recorded.
        video = fake_video(self.dir)
        old_first = '<a href="/reel/111">a</a><a href="/reel/100">b</a>'
        for after, link in ((old_first, None), (old_first + '<a href="/reel/222">new</a>', "https://www.facebook.com/reel/222")):
            self.profile.pop(POST_URL_KEY, None)
            with patch.object(fb, "REEL_LOOKUP_SECONDS", 4), patch.object(fb, "REEL_LOOKUP_RELOAD_SECONDS", 1):
                async with Harness(MODULE) as harness:
                    await self.serve(harness, reels_before="", reels_after=after)
                    self.assertTrue(await fb.FacebookUploader().upload(video, video_with(), self.profile))
            self.assertEqual(self.profile.get(POST_URL_KEY) or None, link)

    @unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
    async def test_no_confirmation_after_posting_is_unconfirmed_not_failed(self):
        # No banner and no new reel in the Reels list: the post was sent but cannot be confirmed.
        video = fake_video(self.dir)
        with patch.object(fb, "_wait_for_facebook_publish_confirmation", lambda page: _empty()), \
                patch.object(fb, "REEL_LOOKUP_SECONDS", 2), patch.object(fb, "REEL_LOOKUP_RELOAD_SECONDS", 1):
            async with Harness(MODULE) as harness:
                await self.serve(harness, reels_after=REELS_BEFORE)
                with self.assertRaises(UploadUnconfirmed):
                    await fb.FacebookUploader().upload(video, video_with(), self.profile)
        self.assertEqual(len(self.posted), 1)

    @unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
    async def test_no_banner_but_a_new_reel_in_the_list_counts_as_posted(self):
        video = fake_video(self.dir)
        with patch.object(fb, "_wait_for_facebook_publish_confirmation", lambda page: _empty()), \
                patch.object(fb, "REEL_LOOKUP_RELOAD_SECONDS", 1):
            async with Harness(MODULE) as harness:
                await self.serve(harness)
                ok = await fb.FacebookUploader().upload(video, video_with(), self.profile)
        self.assertTrue(ok)
        self.assertEqual(len(self.posted), 1)
        self.assertEqual(self.profile[POST_URL_KEY], "https://www.facebook.com/reel/222")

    @unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
    async def test_a_locked_account_fails_before_anything_is_uploaded(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            async def handler(route, request):
                await route.fulfill(
                    status=200, content_type="text/html; charset=utf-8",
                    body="<script>history.replaceState({}, '', '/checkpoint/123/')</script>locked",
                )

            await harness.route("https://www.facebook.com/**", handler)
            ok = await fb.FacebookUploader().upload(video, video_with(), self.profile)
        self.assertFalse(ok)
        self.assertIn("khoá", self.profile[UPLOAD_ERROR_KEY])


async def _empty():
    return ""





if __name__ == "__main__":
    unittest.main()
