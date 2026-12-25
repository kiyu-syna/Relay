import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from core.patchright_runtime import async_playwright

from profile_automation.uploaders import youtube_uploader as module
from profile_automation.uploaders.base_uploader import (
    POST_URL_KEY,
    UPLOAD_ERROR_KEY,
    UploadLimitReached,
    UploadSkipped,
    UploadUnconfirmed,
)
from profile_automation.uploaders.tests.browser_harness import Harness, browser_executable, fake_video
from profile_automation.uploaders.youtube_uploader import (
    YOUTUBE_CHECK_COMPLETE,
    YOUTUBE_CHECK_COPYRIGHT,
    YOUTUBE_CHECK_DIALOG_CLOSED,
    YOUTUBE_CHECK_PENDING,
    _classify_youtube_check_status,
    _youtube_file_chooser,
    _youtube_upload_textbox,
    youtube_video_url_from_links,
)
from profile_automation.watchers.douyin_video import DouyinVideo
from services.browser import live_view

MODULE = "profile_automation.uploaders.async_base"


class PageCase(unittest.IsolatedAsyncioTestCase):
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


class ClassifyTests(unittest.TestCase):
    def test_copyright_claim_is_classified_for_cancellation(self):
        result = _classify_youtube_check_status(["Đã kiểm tra xong. Phát hiện nội dung được xác nhận quyền sở hữu."])
        self.assertEqual(result, YOUTUBE_CHECK_COPYRIGHT)

    def test_completed_check_without_copyright_can_continue(self):
        self.assertEqual(
            _classify_youtube_check_status(["Đã kiểm tra xong. Không phát hiện vấn đề nào."]), YOUTUBE_CHECK_COMPLETE
        )
        self.assertEqual(_classify_youtube_check_status(["Checks complete. No issues found."]), YOUTUBE_CHECK_COMPLETE)

    def test_upload_progress_is_not_mistaken_for_completed_check(self):
        self.assertEqual(_classify_youtube_check_status(["Đang kiểm tra 5% ... Còn 10 phút"]), YOUTUBE_CHECK_PENDING)


class SelectorTests(unittest.TestCase):
    def test_upload_textbox_targets_the_visible_enabled_editor(self):
        page = Mock()
        matches = Mock()
        page.locator.return_value = matches
        self.assertIs(_youtube_upload_textbox(page, required=True), matches.first)
        page.locator.assert_called_once_with(
            'div#textbox[role="textbox"][contenteditable="true"]'
            '[aria-required="true"][aria-disabled="false"]:visible'
        )

    def test_file_chooser_is_scoped_to_an_enabled_upload_button(self):
        page = Mock()
        matches = Mock()
        page.locator.return_value = matches
        self.assertIs(_youtube_file_chooser(page), matches.first)
        page.locator.assert_called_once_with(
            'button[aria-label="Chọn tệp"][aria-disabled="false"], '
            'button[aria-label="Select files"][aria-disabled="false"]'
        )


class ConfirmationTests(PageCase):
    async def test_published_when_the_share_box_is_open_over_the_radios(self):
        await self.show(
            '<tp-yt-paper-radio-button name="PUBLIC">Public</tp-yt-paper-radio-button>'
            '<ytcp-video-share-dialog><a href="https://youtu.be/AbCdEfGhIjK">link</a></ytcp-video-share-dialog>'
        )
        self.assertEqual(await module._youtube_publish_confirmation_signal(self.page), "share_dialog")

    async def test_not_published_while_the_visibility_step_is_still_open(self):
        # Words like these sit on the page before the button is pressed.
        await self.show('<tp-yt-paper-radio-button name="PUBLIC">Public</tp-yt-paper-radio-button><p>Published</p>')
        self.assertEqual(await module._youtube_publish_confirmation_signal(self.page), "")

    async def test_published_once_the_visibility_step_is_gone(self):
        await self.show("<p>channel page</p>")
        self.assertEqual(await module._youtube_publish_confirmation_signal(self.page), "visibility_step_closed")

    async def test_a_closed_tab_is_not_a_confirmation(self):
        await self.page.close()
        self.assertEqual(await module._youtube_publish_confirmation_signal(self.page), "")

    async def test_the_wait_presses_save_again_when_the_first_press_did_not_reach_studio(self):
        await self.show(
            '<tp-yt-paper-radio-button name="PUBLIC">Public</tp-yt-paper-radio-button>'
            '<ytcp-button id="done-button"><button aria-label="Save" aria-disabled="false" '
            "onclick=\"window.presses=(window.presses||0)+1; if (window.presses>=1) document.querySelector('tp-yt-paper-radio-button').remove()\">"
            "Save</button></ytcp-button>"
        )
        with patch.object(module, "SAVE_RETRY_SECONDS", 1):
            signal = await module._wait_for_youtube_publish_confirmation(self.page, timeout_seconds=15)
        self.assertEqual(signal, "visibility_step_closed")
        self.assertEqual(await self.page.evaluate("window.presses", isolated_context=False), 1)

    async def test_the_wait_gives_up_with_an_empty_signal(self):
        await self.show('<tp-yt-paper-radio-button name="PUBLIC">Public</tp-yt-paper-radio-button>')
        self.assertEqual(await module._wait_for_youtube_publish_confirmation(self.page, timeout_seconds=0.3), "")


class VisibilityTests(PageCase):
    RADIO = (
        '<tp-yt-paper-radio-button name="PUBLIC" aria-disabled="false" aria-checked="{checked}">'
        '<div id="radioContainer" onclick="this.parentElement.setAttribute(\'aria-checked\',\'true\'); '
        'window.clicks=(window.clicks||0)+1">o</div></tp-yt-paper-radio-button>'
    )

    async def test_selects_exact_public_radio_and_confirms_checked_state(self):
        await self.show(self.RADIO.format(checked="false"))
        await module._select_public_visibility(self.page, timeout_seconds=3)
        self.assertEqual(await self.page.evaluate("window.clicks", isolated_context=False), 1)

    async def test_already_public_does_not_click_again(self):
        await self.show(self.RADIO.format(checked="true"))
        await module._select_public_visibility(self.page, timeout_seconds=3)
        self.assertIsNone(await self.page.evaluate("window.clicks", isolated_context=False))

    async def test_a_missing_public_option_times_out(self):
        await self.show("<p>nothing</p>")
        with self.assertRaises(TimeoutError):
            await module._select_public_visibility(self.page, timeout_seconds=1)


class AdvanceTests(PageCase):
    async def test_keeps_pressing_next_until_visibility_step_shows(self):
        await self.show(
            '<button aria-label="Next" aria-disabled="false" onclick="window.n=(window.n||0)+1; '
            "if (window.n>=3) document.body.insertAdjacentHTML('beforeend', "
            "'<tp-yt-paper-radio-button name=&quot;PUBLIC&quot; aria-disabled=&quot;false&quot;>p</tp-yt-paper-radio-button>')\">Next</button>"
        )
        progress = Mock()
        await module._advance_to_visibility_step(self.page, progress)
        self.assertEqual(await self.page.evaluate("window.n", isolated_context=False), 3)
        self.assertEqual(progress.call_count, 3)

    async def test_stops_immediately_when_already_on_visibility_step(self):
        await self.show(
            '<button aria-label="Next" aria-disabled="false" onclick="window.n=1">Next</button>'
            '<tp-yt-paper-radio-button name="PUBLIC" aria-disabled="false">p</tp-yt-paper-radio-button>'
        )
        await module._advance_to_visibility_step(self.page)
        self.assertIsNone(await self.page.evaluate("window.n", isolated_context=False))

    async def test_the_survey_card_over_next_is_dismissed(self):
        await self.show('<button onclick="this.remove(); window.dismissed=1">No thanks</button>')
        await module._dismiss_youtube_popups(self.page)
        self.assertEqual(await self.page.evaluate("window.dismissed", isolated_context=False), 1)


class WaitForChecksTests(unittest.IsolatedAsyncioTestCase):
    """Studio leaves the closed dialog in the DOM, so only visible progress labels count."""

    @staticmethod
    def make_page(label_texts, form_visible: bool):
        texts = iter(label_texts)
        labels = MagicMock()
        labels.all_inner_texts = AsyncMock(side_effect=lambda: next(texts, []))
        form = MagicMock()
        form.is_visible = AsyncMock(return_value=form_visible)
        page = MagicMock()
        none_found = MagicMock()
        none_found.count = AsyncMock(return_value=0)
        page.get_by_text.return_value = none_found

        def locator(selector):
            if "progress-label" in selector:
                return labels
            holder = MagicMock()
            holder.first = form
            return holder

        page.locator.side_effect = locator
        return page

    async def wait(self, page):
        clock = {"now": 0.0}

        async def sleep(seconds):
            clock["now"] += seconds

        with patch.object(module.time, "monotonic", side_effect=lambda: clock["now"]), patch.object(
            module.async_wait, "sleep", sleep
        ):
            result = await module._wait_for_youtube_checks_complete(page, "3", "video-1", timeout_seconds=900)
        return result, clock["now"]

    async def test_stops_quickly_when_the_upload_dialog_closes(self):
        page = self.make_page([["Đã hoàn tất quá trình tải lên ... Quá trình xử lý sẽ sớm bắt đầu"]], form_visible=False)
        result, elapsed = await self.wait(page)
        self.assertEqual(result, YOUTUBE_CHECK_DIALOG_CLOSED)
        self.assertLess(elapsed, 60)

    async def test_keeps_waiting_while_the_form_is_open_without_a_label(self):
        page = self.make_page([[]] * 18 + [["Đã kiểm tra xong. Không phát hiện vấn đề nào."]], form_visible=True)
        result, _elapsed = await self.wait(page)
        self.assertEqual(result, YOUTUBE_CHECK_COMPLETE)

    async def test_gives_up_with_a_timeout_after_the_limit(self):
        page = self.make_page([["Đang kiểm tra 5%"]] * 10_000, form_visible=True)
        result, elapsed = await self.wait(page)
        self.assertEqual(result, module.YOUTUBE_CHECK_TIMEOUT)
        self.assertGreaterEqual(elapsed, 900)

    def test_only_visible_progress_labels_are_read(self):
        self.assertTrue(module.YOUTUBE_PROGRESS_LABEL_SELECTOR.endswith(":visible"))


class PostUrlTests(unittest.IsolatedAsyncioTestCase):
    def test_picks_the_video_link_and_ignores_studio_and_channel_links(self):
        hrefs = [
            "https://studio.youtube.com/channel/UCabc/videos",
            "https://www.youtube.com/channel/UCabc",
            "https://youtu.be/AbCdEfGhIjK",
        ]
        self.assertEqual(youtube_video_url_from_links(hrefs), "https://youtube.com/shorts/AbCdEfGhIjK")

    def test_normalises_watch_and_short_links_to_a_shorts_url(self):
        self.assertEqual(
            youtube_video_url_from_links(["https://www.youtube.com/watch?v=AbCdEfGhIjK&t=3"]),
            "https://youtube.com/shorts/AbCdEfGhIjK",
        )
        self.assertEqual(
            youtube_video_url_from_links(["https://www.youtube.com/shorts/AbCdEfGhIjK"]),
            "https://youtube.com/shorts/AbCdEfGhIjK",
        )

    def test_regular_video_uses_a_watch_link(self):
        self.assertEqual(
            youtube_video_url_from_links(["https://youtu.be/AbCdEfGhIjK"], regular=True),
            "https://youtube.com/watch?v=AbCdEfGhIjK",
        )

    def test_returns_empty_when_there_is_no_video_link(self):
        self.assertEqual(youtube_video_url_from_links(["https://studio.youtube.com/"]), "")
        self.assertEqual(youtube_video_url_from_links([]), "")

    async def test_remember_keeps_the_first_link_and_never_raises(self):
        progress = Mock()
        profile = {}
        page = MagicMock()
        page.evaluate = AsyncMock(return_value=["https://youtu.be/AbCdEfGhIjK"])
        await module._remember_youtube_post_url(page, profile, progress)
        self.assertEqual(profile[POST_URL_KEY], "https://youtube.com/shorts/AbCdEfGhIjK")
        page.evaluate = AsyncMock(return_value=["https://youtu.be/ZZZZZZZZZZZ"])
        await module._remember_youtube_post_url(page, profile, progress)
        self.assertEqual(profile[POST_URL_KEY], "https://youtube.com/shorts/AbCdEfGhIjK")
        broken = MagicMock()
        broken.evaluate = AsyncMock(side_effect=RuntimeError("page closed"))
        await module._remember_youtube_post_url(broken, {}, progress)


class TextTests(unittest.TestCase):
    def video(self, desc):
        return DouyinVideo(
            aweme_id="1", share_url="", desc=desc, create_time=0, duration_ms=1000,
            like_count=0, play_count=0, author_uid="1", author_nickname="n",
        )

    def test_hashtags_go_to_the_description_and_not_the_title(self):
        title, tags = module._build_youtube_text("clip.mp4", self.video("Xin chào #a #b #a"), {})
        self.assertEqual(title, "Xin chào")
        self.assertEqual(tags, "#a #b")

    def test_the_title_is_cut_at_100_characters_and_falls_back_to_the_file_name(self):
        self.assertEqual(len(module._build_youtube_text("c.mp4", self.video("x" * 300), {})[0]), 100)
        self.assertEqual(module._build_youtube_text("my clip.mp4", self.video("#only"), {})[0], "my clip")

    def test_the_runtime_caption_wins_unless_the_original_is_asked_for(self):
        profile = {"_runtime_caption": "đã dịch"}
        self.assertEqual(module._build_youtube_text("c.mp4", self.video("gốc"), profile)[0], "đã dịch")
        profile["youtube"] = {"use_original_desc": True}
        self.assertEqual(module._build_youtube_text("c.mp4", self.video("gốc"), profile)[0], "gốc")

    def test_a_typed_title_wins_and_the_whole_caption_becomes_the_description(self):
        profile = {"_runtime_youtube_title": "  My <own>\n title ", "_runtime_caption": "Xin chào #a"}
        self.assertEqual(module._build_youtube_text("c.mp4", self.video("x"), profile), ("My own title", "Xin chào #a"))


FAKE_STUDIO = """<!doctype html><html><body>
<div id="banner"></div>
<ytcp-button-shape><button aria-label="Create" aria-disabled="false" id="create">Create</button></ytcp-button-shape>
<tp-yt-paper-item test-id="upload" id="menu" hidden>Upload videos</tp-yt-paper-item>
<ytcp-uploads-dialog id="dlg" hidden>
  <button aria-label="Select files" aria-disabled="false" id="select">Select files</button>
  <input type="file" id="file" accept="video/*" hidden>
  <div id="form" hidden>
    <div id="textbox" role="textbox" contenteditable="true" aria-required="true" aria-disabled="false" style="min-height:24px;border:1px solid"></div>
    <div id="textbox" role="textbox" contenteditable="true" aria-required="false" aria-disabled="false" style="min-height:24px;border:1px solid"></div>
    <span class="progress-label style-scope ytcp-video-upload-progress" id="label">Uploading 10%</span>
    <a href="https://youtu.be/AbCdEfGhIjK">video</a>
    <button aria-label="Next" aria-disabled="false" id="next">Next</button>
    <div id="vis" hidden>
      <tp-yt-paper-radio-button name="PUBLIC" aria-disabled="false" aria-checked="false">
        <div id="radioContainer">o</div>
      </tp-yt-paper-radio-button>
    </div>
    <ytcp-button id="done-button"><button aria-label="Save" aria-disabled="false" id="save">Save</button></ytcp-button>
  </div>
</ytcp-uploads-dialog>
<ytcp-video-share-dialog id="share" hidden><a href="https://youtu.be/AbCdEfGhIjK">share</a></ytcp-video-share-dialog>
<script>
  const $ = id => document.getElementById(id);
  const opts = window.__opts;
  let nexts = 0;
  $('create').onclick = () => { $('menu').hidden = false; };
  $('menu').onclick = () => { $('dlg').hidden = false; };
  $('select').onclick = () => $('file').click();
  $('file').addEventListener('change', e => {
    $('select').hidden = true; $('form').hidden = false;
    document.querySelectorAll('#textbox')[0].innerText = e.target.files[0].name;
    setTimeout(() => { $('label').innerText = opts.label; }, 600);
    if (opts.banner) $('banner').innerText = opts.banner;
  });
  $('next').onclick = () => { nexts += 1; if (nexts >= 3) { $('vis').hidden = false; } };
  $('radioContainer').onclick = e => e.target.parentElement.setAttribute('aria-checked', 'true');
  $('save').onclick = async () => {
    const boxes = document.querySelectorAll('#textbox');
    window.__saved = {title: boxes[0].innerText, description: boxes[1].innerText};
    await fetch('/youtubei/v1/save', {method: 'POST', body: JSON.stringify(window.__saved)});
    if (opts.confirm) { $('vis').hidden = true; $('share').hidden = false; }
  };
</script></body></html>"""

OK_LABEL = "Checks complete. No issues found."


def video_with(desc="Tiêu đề thử #relay #short"):
    return DouyinVideo(
        aweme_id="654", share_url="", desc=desc, create_time=0, duration_ms=20000,
        like_count=0, play_count=0, author_uid="1", author_nickname="n",
    )


class YouTubeUploaderInBrowserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        if not browser_executable():
            self.skipTest("needs Chrome or Edge installed")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        self.public_after_save = False
        self.public_from_the_start = False
        for target in (
            patch.object(live_view, "live_dir", return_value=Path(folder.name) / "live"),
            patch.object(module, "already_shorts_ready", Mock(return_value=True)),
            patch.object(module, "AFTER_PUBLISH_SECONDS", 0.2),
            patch.object(module, "PUBLIC_LINK_WAIT_SECONDS", 2),
            patch.object(module, "PUBLIC_LINK_EVERY_SECONDS", 0.3),
            patch.object(module, "_youtube_video_is_public", self.is_public),
        ):
            target.start()
            self.addCleanup(target.stop)
        self.profile = {"id": "1", "youtube": {"enabled": True}, "browser": {"provider": "local_chromium"}}
        self.saved = []

    async def serve(self, harness, **opts):
        opts = {"label": OK_LABEL, "confirm": True, "banner": "", **opts}
        page = FAKE_STUDIO.replace("<script>", f"<script>window.__opts = {json.dumps(opts)};", 1)

        async def handler(route, request):
            if request.url.endswith("/youtubei/v1/save"):
                self.saved.append(json.loads(request.post_data))
                await route.fulfill(status=200, body="{}")
            else:
                await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=page)

        await harness.route("https://studio.youtube.com/**", handler)

    def is_public(self, url, profile):
        return self.public_from_the_start or (self.public_after_save and bool(self.saved))

    async def upload_without_studio_confirming(self):
        original = module._wait_for_youtube_publish_confirmation
        with patch.object(
            module, "_wait_for_youtube_publish_confirmation", lambda page: original(page, timeout_seconds=1)
        ):
            async with Harness(MODULE) as harness:
                await self.serve(harness, confirm=False)
                return await module.YouTubeUploader().upload(fake_video(self.dir), video_with(), self.profile)

    async def test_a_video_that_became_public_is_a_success_even_if_studio_stays_on_the_same_screen(self):
        self.public_after_save = True
        self.assertTrue(await self.upload_without_studio_confirming())
        self.assertEqual(len(self.saved), 1)

    async def test_a_link_that_was_open_before_the_press_is_no_proof(self):
        self.public_from_the_start = True
        with self.assertRaises(UploadUnconfirmed):
            await self.upload_without_studio_confirming()
        shot, = live_view.snapshot()
        self.assertEqual((shot["status"], shot["level"]), ("unconfirmed", "warning"))
        self.assertEqual(shot["post_url"], "https://youtube.com/shorts/AbCdEfGhIjK")

    async def test_publishes_and_records_the_title_description_and_link(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self.serve(harness)
            ok = await module.YouTubeUploader().upload(video, video_with(), self.profile)
        self.assertTrue(ok)
        self.assertEqual(self.saved, [{"title": "Tiêu đề thử", "description": "#relay #short"}])  # one save only
        self.assertEqual(self.profile[POST_URL_KEY], "https://youtube.com/shorts/AbCdEfGhIjK")

    async def test_a_copyright_claim_is_skipped_and_never_saved(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self.serve(harness, label="Checks complete. Copyright claim found.")
            with self.assertRaises(UploadSkipped):
                await module.YouTubeUploader().upload(video, video_with(), self.profile)
        self.assertEqual(self.saved, [])

    async def test_the_daily_limit_banner_is_a_limit(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self.serve(harness, label="Uploading 50%", banner="Daily upload limit reached")
            with self.assertRaises(UploadLimitReached):
                await module.YouTubeUploader().upload(video, video_with(), self.profile)
        self.assertEqual(self.saved, [])

    async def test_a_verification_request_fails_with_instructions(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self.serve(harness, label="Uploading 50%", banner="Verify your identity")
            ok = await module.YouTubeUploader().upload(video, video_with(), self.profile)
        self.assertFalse(ok)
        self.assertIn("xác minh danh tính", self.profile[UPLOAD_ERROR_KEY])
        self.assertEqual(self.saved, [])

    async def test_a_save_that_studio_never_confirms_is_unconfirmed(self):
        video = fake_video(self.dir)
        original = module._wait_for_youtube_publish_confirmation
        with patch.object(
            module, "_wait_for_youtube_publish_confirmation", lambda page: original(page, timeout_seconds=2)
        ):
            async with Harness(MODULE) as harness:
                await self.serve(harness, confirm=False)
                with self.assertRaises(UploadUnconfirmed):
                    await module.YouTubeUploader().upload(video, video_with(), self.profile)
        self.assertEqual(len(self.saved), 1)


class PublicLinkTests(unittest.TestCase):
    URL = "https://youtube.com/shorts/AbCdEfGhIjK"

    def test_only_an_open_link_counts_as_public(self):
        for status, expected in ((200, True), (401, False), (403, False), (404, False)):
            with patch.object(module.requests, "get", return_value=Mock(status_code=status)):
                self.assertIs(module._youtube_video_is_public(self.URL, {}), expected)
        with patch.object(module.requests, "get", side_effect=module.requests.ConnectionError):
            self.assertFalse(module._youtube_video_is_public(self.URL, {}))

    def test_goes_through_the_profiles_proxy_or_not_at_all(self):
        proxy = {"enabled": True, "server": "10.0.0.1:8080", "username": "u", "password": "p"}
        with patch.object(module.requests, "get", return_value=Mock(status_code=200)) as get:
            module._youtube_video_is_public(self.URL, {"browser": {"proxy": proxy}})
            self.assertEqual(get.call_args.kwargs["proxies"]["https"], "http://u:p@10.0.0.1:8080")
            get.reset_mock()
            self.assertFalse(module._youtube_video_is_public(self.URL, {"browser": {"proxy": {"enabled": True}}}))
            get.assert_not_called()


class PrepareTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        self.source = fake_video(self.dir)
        self.ctx = MagicMock(video_path=self.source, profile_id="1", video_id="9", temp_files=[])
        self.ctx.profile = {"_workload_priority": 5}
        self.ctx.config = {"preset": "FAST", "crf": 20}

    async def test_regular_video_keeps_the_original_file_without_short_conversion(self):
        self.ctx.config["video_type"] = "regular"
        with patch.object(module, "already_shorts_ready") as ready, patch.object(
            module, "convert_to_youtube_shorts"
        ) as convert:
            self.assertEqual(await module.YouTubeUploader().prepare(self.ctx), self.source)
        ready.assert_not_called()
        convert.assert_not_called()
        self.assertEqual(self.ctx.temp_files, [])

    async def test_a_file_that_is_already_shorts_ready_is_uploaded_as_it_is(self):
        with patch.object(module, "already_shorts_ready", Mock(return_value=True)), patch.object(
            module, "convert_to_youtube_shorts"
        ) as convert:
            self.assertEqual(await module.YouTubeUploader().prepare(self.ctx), self.source)
        convert.assert_not_called()
        self.assertEqual(self.ctx.temp_files, [])

    async def test_other_files_are_converted_off_the_event_loop_and_the_copy_is_tracked_for_deletion(self):
        converted = os.path.join(self.dir, "short.mp4")
        Path(converted).write_bytes(b"x")
        seen = {}

        def fake_convert(path, **kwargs):
            import threading

            seen["thread"] = threading.current_thread() is not threading.main_thread()
            seen["kwargs"] = kwargs
            return converted

        with patch.object(module, "already_shorts_ready", Mock(return_value=False)), patch.object(
            module, "convert_to_youtube_shorts", fake_convert
        ):
            result = await module.YouTubeUploader().prepare(self.ctx)
        self.assertEqual(result, converted)
        self.assertEqual(self.ctx.temp_files, [converted])
        self.assertTrue(seen["thread"])
        self.assertEqual((seen["kwargs"]["preset"], seen["kwargs"]["crf"], seen["kwargs"]["priority"]), ("fast", 20, 5))

    async def test_a_conversion_error_is_recorded_and_raised(self):
        recorded = AsyncMock()
        with patch.object(module, "already_shorts_ready", Mock(return_value=False)), patch.object(
            module, "convert_to_youtube_shorts", Mock(side_effect=module.YouTubeShortsConversionError("ffmpeg lỗi"))
        ), patch.object(module, "arecord_browser_diagnostic", recorded):
            with self.assertRaises(module.YouTubeShortsConversionError):
                await module.YouTubeUploader().prepare(self.ctx)
        recorded.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
