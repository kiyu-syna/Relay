import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from core.patchright_runtime import async_playwright

from profile_automation.uploaders import tiktok_uploader
from profile_automation.uploaders.base_uploader import (
    POST_URL_KEY,
    UPLOAD_ERROR_KEY,
    UploadSkipped,
    UploadUnconfirmed,
)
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


class ConfirmationSignalTests(PageCase):
    async def test_visible_success_text(self):
        await self.show("<p>Manage posts</p>")
        self.assertEqual(await tiktok_uploader._publish_confirmation_signal(self.page), 'text="Manage posts"')

    async def test_the_uploaded_label_beside_the_file_is_not_a_confirmation(self):
        await self.show("<p>Uploaded</p>")
        self.assertEqual(await tiktok_uploader._publish_confirmation_signal(self.page), "")

    async def test_text_already_visible_before_posting_is_ignored(self):
        await self.show("<p>Manage posts</p>")
        before = await tiktok_uploader._visible_confirmation_texts(self.page)
        self.assertEqual(before, frozenset({"Manage posts"}))
        self.assertEqual(await tiktok_uploader._publish_confirmation_signal(self.page, before), "")

    async def test_a_toast_is_a_confirmation(self):
        await self.show('<div role="alert">Video của bạn đã đăng thành công</div>')
        self.assertIn("toast=", await tiktok_uploader._publish_confirmation_signal(self.page))

    async def test_the_content_page_url_is_a_confirmation(self):
        page = MagicMock()
        page.get_by_text.side_effect = RuntimeError("not visible")
        page.url = "https://www.tiktok.com/tiktokstudio/content"
        self.assertEqual(
            await tiktok_uploader._publish_confirmation_signal(page),
            'url="https://www.tiktok.com/tiktokstudio/content"',
        )

    async def test_the_wait_polls_until_a_signal_appears(self):
        await self.show("<p>nothing yet</p>")
        await self.page.evaluate("setTimeout(() => document.body.insertAdjacentHTML('beforeend', '<p>Manage posts</p>'), 900)")
        signal = await tiktok_uploader._wait_for_publish_confirmation(self.page, timeout_seconds=15)
        self.assertEqual(signal, 'text="Manage posts"')

    async def test_the_wait_gives_up_with_an_empty_signal(self):
        await self.show("<p>nothing</p>")
        self.assertEqual(await tiktok_uploader._wait_for_publish_confirmation(self.page, timeout_seconds=0.2), "")


class PageHelperTests(PageCase):
    async def test_a_tip_covering_the_form_is_closed(self):
        await self.show('<button onclick="this.remove()">Got it</button>')
        self.assertEqual(await tiktok_uploader._dismiss_guides(self.page), 1)
        self.assertEqual(await self.page.locator("button").count(), 0)

    async def test_a_scrambled_caption_is_detected_and_a_correct_one_is_not(self):
        await self.show('<div id="c" contenteditable="true">relayTest đăng thử Relay #test #</div>')
        box = await self.page.query_selector("#c")
        self.assertFalse(await tiktok_uploader._caption_is_intact(box, "Test đăng thử Relay #test #demo #relay"))
        await self.show('<div id="c" contenteditable="true">Test đăng thử Relay <span>#test</span>  #demo #relay</div>')
        box = await self.page.query_selector("#c")
        self.assertTrue(await tiktok_uploader._caption_is_intact(box, "Test đăng thử Relay #test #demo #relay"))

    async def test_no_tip_means_nothing_is_clicked_and_nothing_waits(self):
        await self.show("<button>Post</button>")
        self.assertEqual(await tiktok_uploader._dismiss_guides(self.page), 0)

    async def test_the_exit_prompt_is_cancelled_to_keep_the_draft(self):
        await self.show(
            '<div role="dialog">Are you sure you want to exit?'
            '<button onclick="window.cancelled=1">Cancel</button><button>Exit</button></div>'
        )
        self.assertTrue(await tiktok_uploader._cancel_exit_prompt(self.page))
        self.assertEqual(await self.page.evaluate("window.cancelled", isolated_context=False), 1)

    async def test_no_exit_prompt_means_nothing_is_clicked(self):
        await self.show("<p>form</p>")
        self.assertFalse(await tiktok_uploader._cancel_exit_prompt(self.page))

    async def test_the_post_now_prompt_is_accepted(self):
        await self.show('<div role="dialog"><button onclick="window.now=1">Post now</button></div>')
        await tiktok_uploader._confirm_post_while_checking(self.page, timeout_seconds=3)
        self.assertEqual(await self.page.evaluate("window.now", isolated_context=False), 1)

    async def test_the_caption_is_typed_with_hashtags_as_tiktok_expects(self):
        await self.show('<div class="notranslate" contenteditable="true" style="min-height:30px"></div>')
        await self.page.locator("div.notranslate").click()
        await tiktok_uploader._type_caption_with_tiktok_hashtags(self.page, "xin chào #relay hay")
        text = await self.page.locator("div.notranslate").inner_text()
        self.assertIn("xin chào", text)
        self.assertIn("#relay", text)

    async def test_the_caption_waits_for_tiktok_to_prefill_the_file_name(self):
        await self.show('<div class="notranslate" contenteditable="true"></div>')
        self.assertFalse(await tiktok_uploader._caption_prefilled(self.page))
        await self.page.locator("div.notranslate").evaluate("e => e.innerText = 'clip.mp4'")
        self.assertTrue(await tiktok_uploader._caption_prefilled(self.page))


class PostButtonTests(unittest.IsolatedAsyncioTestCase):
    def _locator(self, count):
        found = MagicMock()
        found.count = AsyncMock(return_value=count)
        return found

    async def test_prefers_tiktoks_own_post_button_test_id(self):
        page = MagicMock()
        by_id = self._locator(1)
        page.locator.return_value = by_id
        self.assertIs(await tiktok_uploader._find_post_button(page), by_id.last)
        page.locator.assert_called_once_with('button[data-e2e="post_video_button"]')
        page.get_by_role.assert_not_called()

    async def test_uses_a_button_named_exactly_post_when_the_test_id_is_missing(self):
        page = MagicMock()
        page.locator.return_value = self._locator(0)
        exact = self._locator(2)
        page.get_by_role.return_value = exact
        self.assertIs(await tiktok_uploader._find_post_button(page), exact.last)

    async def test_falls_back_to_the_broad_match_when_no_exact_button(self):
        page = MagicMock()
        broad = self._locator(0)
        page.locator.return_value = broad
        page.get_by_role.return_value = self._locator(0)
        self.assertIs(await tiktok_uploader._find_post_button(page), broad.last)

    def test_only_the_post_button_matches_not_the_posts_menu_or_neighbours(self):
        matches = tiktok_uploader.POST_BUTTON_NAME.match
        for name in ("Post", "Đăng", " Đăng "):
            self.assertTrue(matches(name), name)
        for name in ("Posts", "Bài đăng", "Hủy bỏ", "Discard", "Save draft", "Post now", "Thời điểm đăng"):
            self.assertFalse(matches(name), name)


class ClickAndConfirmTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for name in ("_dismiss_guides", "_describe_button", "_confirm_post_while_checking", "_cancel_exit_prompt"):
            target = patch.object(tiktok_uploader, name, AsyncMock(return_value=False if name == "_cancel_exit_prompt" else None))
            target.start()
            self.addCleanup(target.stop)

    def post_page(self, url=None, button_enabled=True, button_visible=True):
        page = MagicMock()
        page.url = url or tiktok_uploader.UPLOAD_URL
        button = AsyncMock()
        button.is_visible.return_value = button_visible
        button.is_enabled.return_value = button_enabled
        return page, button

    async def click_and_confirm(self, page, button, waits, signal="", ctx=None):
        with patch.object(tiktok_uploader, "_wait_for_publish_confirmation", AsyncMock(side_effect=waits)), patch.object(
            tiktok_uploader, "_publish_confirmation_signal", AsyncMock(return_value=signal)
        ):
            return await tiktok_uploader._click_post_and_confirm(
                page, button, ignore=frozenset(), is_safe=True, progress=Mock(), ctx=ctx
            )

    async def test_a_post_click_that_changed_nothing_is_clicked_once_more(self):
        page, button = self.post_page()
        confirmation = await self.click_and_confirm(page, button, ["", 'url="https://www.tiktok.com/tiktokstudio/content"'])
        self.assertIn("tiktokstudio/content", confirmation)
        self.assertEqual(button.click.await_count, 2)

    async def test_a_slow_post_is_not_clicked_twice(self):
        for kwargs in ({"button_enabled": False}, {"button_visible": False}, {"url": "https://www.tiktok.com/tiktokstudio/content"}):
            page, button = self.post_page(**kwargs)
            confirmation = await self.click_and_confirm(page, button, ["", ""])
            self.assertEqual(confirmation, "")
            self.assertEqual(button.click.await_count, 1, kwargs)

    async def test_a_confirmed_post_is_clicked_once(self):
        page, button = self.post_page()
        confirmation = await self.click_and_confirm(page, button, ['text="Manage posts"'])
        self.assertEqual(confirmation, 'text="Manage posts"')
        self.assertEqual(button.click.await_count, 1)

    async def test_a_confirmation_that_appears_after_the_first_wait_prevents_the_second_click(self):
        page, button = self.post_page()
        confirmation = await self.click_and_confirm(page, button, ["", 'text="Manage posts"'], signal='text="Manage posts"')
        self.assertEqual(confirmation, 'text="Manage posts"')
        self.assertEqual(button.click.await_count, 1)

    async def test_a_covered_post_button_falls_back_to_a_forced_click(self):
        page, button = self.post_page()
        button.click.side_effect = [RuntimeError("element intercepts pointer events"), None]
        await self.click_and_confirm(page, button, ['text="Manage posts"'])
        self.assertEqual(button.click.await_args_list[1].kwargs, {"force": True})

    async def test_a_click_that_never_went_through_is_a_failure_not_an_unconfirmed_post(self):
        page, button = self.post_page()
        button.click.side_effect = RuntimeError("post click failed")
        ctx = MagicMock(submitted=False)
        ctx.mark_submitted.side_effect = lambda: setattr(ctx, "submitted", True)
        with self.assertRaises(RuntimeError):
            await self.click_and_confirm(page, button, [], ctx=ctx)
        self.assertFalse(ctx.submitted)

    async def test_a_second_click_that_fails_leaves_the_first_one_standing(self):
        page, button = self.post_page()
        button.click.side_effect = [None, RuntimeError("boom"), RuntimeError("boom")]
        ctx = MagicMock(submitted=False)
        ctx.mark_submitted.side_effect = lambda: setattr(ctx, "submitted", True)
        with self.assertRaises(RuntimeError):
            await self.click_and_confirm(page, button, [""], ctx=ctx)
        self.assertTrue(ctx.submitted)  # the first click may have posted


class PostRequestWatchTests(unittest.IsolatedAsyncioTestCase):
    def test_finds_ids_in_nested_responses(self):
        found = tiktok_uploader._find_post_ids({"data": {"item": {"item_id": "7731234567890123456", "n": 1}}, "id": "12"})
        self.assertEqual(found, ["item_id=7731234567890123456"])

    async def test_records_xhr_calls_and_post_ids(self):
        page = MagicMock()
        seen = tiktok_uploader.watch_post_requests(page)
        capture = page.on.call_args.args[1]
        response = MagicMock()
        response.url = "https://www.tiktok.com/tiktok/web/project/post/v1/?x=1"
        response.status = 200
        response.request.resource_type = "xhr"
        response.request.method = "POST"
        response.headers = {"content-type": "application/json"}
        response.json = AsyncMock(return_value={"item_id": "7731234567890123456"})
        capture(response)
        await seen.settle()
        self.assertEqual(len(seen), 1)
        self.assertIn("POST www.tiktok.com/tiktok/web/project/post/v1/ 200", seen[0])
        self.assertIn("item_id=7731234567890123456", seen[0])

    async def test_ignores_static_resources_and_survives_odd_responses(self):
        page = MagicMock()
        seen = tiktok_uploader.watch_post_requests(page)
        capture = page.on.call_args.args[1]
        image = MagicMock()
        image.request.resource_type = "image"
        broken = MagicMock()
        broken.request.resource_type = "xhr"
        broken.request.method = "POST"
        broken.url = "https://x.test/a"
        broken.headers = {"content-type": "application/json"}
        broken.json = AsyncMock(side_effect=ValueError("not json"))
        capture(image)
        capture(broken)
        await seen.settle()
        self.assertEqual(seen, [])

    def test_the_link_comes_from_the_call_that_created_the_post(self):
        requests = [
            "POST www.tiktok.com/tiktok/web/project/post/v1/ 200 ids[item_id=7716499139118320903]",
            "POST www.tiktok.com/tiktok/creator/manage/item_list/v1/ 200 ids[item_id=7666701261923749138]",
        ]
        self.assertEqual(tiktok_uploader.tiktok_post_url(requests), "https://www.tiktok.com/@/video/7716499139118320903")

    def test_no_link_when_that_call_was_not_seen(self):
        requests = ["POST www.tiktok.com/tiktok/creator/manage/item_list/v1/ 200 ids[item_id=7666701261923749138]"]
        self.assertEqual(tiktok_uploader.tiktok_post_url(requests), "")


class CooldownTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_gap_between_posts_is_kept_before_a_browser_is_opened(self):
        calls = []

        async def fake_wait(platform, account, seconds, cancel_event=None, on_wait_progress=None):
            calls.append((platform, account, seconds))

        ctx = MagicMock(profile_id="7", video_path="v.mp4", profile={})
        ctx.config = {"min_interval_minutes": 3}
        with patch.object(tiktok_uploader.upload_cooldown, "await_cooldown", fake_wait):
            self.assertEqual(await tiktok_uploader.TikTokUploader().prepare(ctx), "v.mp4")
        self.assertEqual(calls, [("tiktok", "7", 180.0)])

    async def test_a_bad_interval_falls_back_to_ten_minutes(self):
        calls = []

        async def fake_wait(platform, account, seconds, **_):
            calls.append(seconds)

        ctx = MagicMock(profile_id="7", video_path="v.mp4", profile={})
        ctx.config = {"min_interval_minutes": "abc"}
        with patch.object(tiktok_uploader.upload_cooldown, "await_cooldown", fake_wait):
            await tiktok_uploader.TikTokUploader().prepare(ctx)
        self.assertEqual(calls, [600.0])


FAKE_STUDIO = """<!doctype html><html><body>
<button id="select">Select video</button>
<input type="file" id="file" accept="video/*" hidden>
<div id="editor" hidden>
  <div class="notranslate" contenteditable="true" style="min-height:30px;border:1px solid"></div>
  <p id="check"></p>
  <button data-e2e="post_video_button" id="post">Post</button>
</div>
<p id="done"></p>
<script>
  const $ = id => document.getElementById(id);
  $('select').onclick = () => $('file').click();
  $('file').addEventListener('change', e => {
    $('editor').hidden = false;
    document.querySelector('.notranslate').innerText = e.target.files[0].name;
    setTimeout(() => { $('check').innerText = window.__verdict; }, 800);
  });
  $('post').onclick = async () => {
    window.__caption = document.querySelector('.notranslate').innerText;
    if (window.__hide_post) $('post').disabled = true;
    await fetch('/tiktok/web/project/post/v1/', {method: 'POST', body: window.__caption});
    if (window.__confirm) $('done').innerText = 'Manage posts';
  };
</script></body></html>"""

SAFE = "No issues found. However, your video could still be removed later"
RESTRICTED = "Content may be restricted. You can still post"


def video_with(desc="Xin chào #relay"):
    return DouyinVideo(
        aweme_id="321", share_url="", desc=desc, create_time=0, duration_ms=20000,
        like_count=0, play_count=0, author_uid="1", author_nickname="n",
    )


class TikTokUploaderInBrowserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        if not browser_executable():
            self.skipTest("needs Chrome or Edge installed")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        for target in (
            patch.object(live_view, "live_dir", return_value=Path(folder.name) / "live"),
            patch.object(tiktok_uploader.upload_cooldown, "await_cooldown", AsyncMock(return_value=0.0)),
            patch.object(tiktok_uploader, "record_tiktok_upload", Mock()),
        ):
            target.start()
            self.addCleanup(target.stop)
        self.profile = {"id": "tiktok-test", "tiktok": {"enabled": True}, "browser": {"provider": "local_chromium"}}
        self.posted = []

    async def serve(self, harness, *, verdict=SAFE, confirm=True, hide_post=False, page=FAKE_STUDIO):
        page = page.replace(
            "<script>",
            f"<script>window.__verdict = {json.dumps(verdict)}; window.__confirm = {str(confirm).lower()}; "
            f"window.__hide_post = {str(hide_post).lower()};",
            1,
        )

        async def handler(route, request):
            if "/tiktok/web/project/post/" in request.url:
                self.posted.append(request.post_data)
                await route.fulfill(
                    status=200, content_type="application/json", body=json.dumps({"item_id": "7731234567890123456"})
                )
            else:
                await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=page)

        await harness.route("https://www.tiktok.com/**", handler)

    async def test_posts_the_video_and_records_its_link_and_the_cooldown(self):
        video = fake_video(self.dir)
        self.profile["_runtime_caption"] = "Mô tả thử"
        async with Harness(MODULE) as harness:
            await self.serve(harness)
            ok = await tiktok_uploader.TikTokUploader().upload(video, video_with(), self.profile)
        self.assertTrue(ok)
        self.assertEqual(len(self.posted), 1)
        self.assertIn("Mô tả thử", self.posted[0])
        self.assertEqual(self.profile[POST_URL_KEY], "https://www.tiktok.com/@/video/7731234567890123456")
        tiktok_uploader.record_tiktok_upload.assert_called_once_with("tiktok-test")

    async def test_content_that_may_be_restricted_is_skipped_and_never_posted(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self.serve(harness, verdict=RESTRICTED)
            with self.assertRaises(UploadSkipped):
                await tiktok_uploader.TikTokUploader().upload(video, video_with(), self.profile)
        self.assertEqual(self.posted, [])
        tiktok_uploader.record_tiktok_upload.assert_not_called()

    async def test_skip_checks_posts_without_waiting_for_the_verdict(self):
        video = fake_video(self.dir)
        self.profile["tiktok"]["skip_checks"] = True
        async with Harness(MODULE) as harness:
            await self.serve(harness, verdict="")
            ok = await tiktok_uploader.TikTokUploader().upload(video, video_with(), self.profile)
        self.assertTrue(ok)
        self.assertEqual(len(self.posted), 1)

    async def test_a_post_that_was_sent_but_never_confirmed_is_unconfirmed(self):
        video = fake_video(self.dir)
        with patch.object(tiktok_uploader, "POST_RESEND_AFTER_SECONDS", 2), patch.object(tiktok_uploader, "POST_CONFIRM_SECONDS", 4):
            async with Harness(MODULE) as harness:
                await self.serve(harness, confirm=False, hide_post=True)
                with self.assertRaises(UploadUnconfirmed):
                    await tiktok_uploader.TikTokUploader().upload(video, video_with(), self.profile)
        self.assertEqual(len(self.posted), 1)  # the button went dead after the first click: never clicked twice
        tiktok_uploader.record_tiktok_upload.assert_called_once()

    async def test_an_unsolved_captcha_fails_with_a_clear_reason(self):
        video = fake_video(self.dir)
        captcha = FAKE_STUDIO.replace("<p id=\"done\"></p>", '<p id="done"></p><div id="captcha_container" style="width:300px;height:200px">c</div>')
        with patch.object(tiktok_uploader, "CAPTCHA_TIMEOUT_SECONDS", 0):
            async with Harness(MODULE) as harness:
                await self.serve(harness, page=captcha)
                ok = await tiktok_uploader.TikTokUploader().upload(video, video_with(), self.profile)
        self.assertFalse(ok)
        self.assertIn("CAPTCHA", self.profile[UPLOAD_ERROR_KEY])
        from core.account_alerts import verification_hold

        self.assertEqual(verification_hold(self.profile["id"], "tiktok")["kind"], "captcha")
        self.assertEqual(self.posted, [])


if __name__ == "__main__":
    unittest.main()
