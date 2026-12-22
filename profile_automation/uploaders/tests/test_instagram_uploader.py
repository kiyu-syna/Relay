import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from profile_automation.uploaders import instagram_uploader
from profile_automation.uploaders.base_uploader import (
    POST_URL_KEY,
    UPLOAD_ERROR_KEY,
    UploadLimitReached,
    UploadSkipped,
    UploadUnconfirmed,
)
from profile_automation.uploaders.tests.browser_harness import Harness, browser_executable, fake_video
from profile_automation.uploaders.text_limits import build_instagram_caption
from profile_automation.watchers.douyin_video import DouyinVideo
from services.browser import live_view

MODULE = "profile_automation.uploaders.async_base"

# The fake site follows the real flow: Create -> choose a file -> notice -> Next (crop) -> Next (edit)
# -> caption + Share -> media/configure. Button names are Vietnamese, to prove the language match.
FAKE_HOME = """<!doctype html><html><body>
<div role="dialog" id="dlg" hidden>
  <div id="pick">
    <div role="button" id="selectbtn">Chọn từ máy tính</div>
    <input type="file" accept="video/mp4,video/quicktime" hidden>
  </div>
  <div id="notice" hidden>Video posts are now shared as reels<div role="button" id="okbtn">OK</div></div>
  <div id="stepbar" hidden><div role="button" id="next">Tiếp</div></div>
  <div id="stepname"></div>
  <div id="captionstep" hidden>
    <div role="textbox" contenteditable="true" aria-label="Viết chú thích..." style="min-height:30px;border:1px solid"></div>
    <div role="button" id="share">Chia sẻ</div>
  </div>
  <div id="result"></div>
</div>
<a role="link" href="#" id="create"><svg aria-label="Bài viết mới" width="24" height="24"></svg></a>
<script>
  const $ = id => document.getElementById(id);
  let step = 0;
  $('create').onclick = e => { e.preventDefault(); $('dlg').hidden = false; };
  $('selectbtn').onclick = () => document.querySelector('input[type=file]').click();
  document.querySelector('input[type=file]').addEventListener('change', () => {
    $('pick').hidden = true; $('notice').hidden = false; $('stepbar').hidden = false; $('stepname').innerText = 'Crop';
  });
  $('okbtn').onclick = () => { $('notice').hidden = true; };
  $('next').onclick = () => {
    step += 1;
    if (step === 1) $('stepname').innerText = 'Edit';
    if (step >= 2) { $('stepbar').hidden = true; $('captionstep').hidden = false; $('stepname').innerText = 'New reel'; }
  };
  $('share').onclick = async () => {
    window.__caption = document.querySelector('[role=textbox]').innerText;
    $('result').innerText = 'Sharing';
    await fetch('/api/v1/media/configure_to_clips/', {method: 'POST', body: window.__caption});
  };
</script></body></html>"""


def video_with(seconds=30, desc="Xin chào #relay"):
    return DouyinVideo(
        aweme_id="888", share_url="", desc=desc, create_time=0, duration_ms=int(seconds * 1000),
        like_count=0, play_count=0, author_uid="1", author_nickname="n",
    )


class InstagramHelpersTests(unittest.TestCase):
    def test_extra_hashtags_are_dropped_and_length_is_capped(self):
        caption = " ".join(f"#t{i}" for i in range(40)) + " fin"
        built = build_instagram_caption(caption)
        self.assertEqual(built.count("#"), 30)
        self.assertEqual(len(build_instagram_caption("x" * 3000)), 2200)

    def test_configure_answers(self):
        self.assertEqual(instagram_uploader.reel_code_from_configure({"status": "ok", "media": {"code": "Cx1"}}), ("Cx1", ""))
        self.assertEqual(instagram_uploader.reel_code_from_configure({"status": "fail", "message": "bad"}), ("", "bad"))
        self.assertEqual(instagram_uploader.reel_code_from_configure(None), ("", ""))
        # What the web page really answered on 2026-12-23: first "not ready yet", then the post.
        waiting = instagram_uploader.instagram_json('for (;;);{"__ar":1,"payload":{"statusCode":202}}')
        self.assertEqual(instagram_uploader.reel_code_from_configure(waiting), ("", ""))
        done = instagram_uploader.instagram_json('for (;;);{"payload":{"media":{"code":"DhQ-l_1"}}}')
        self.assertEqual(instagram_uploader.reel_code_from_configure(done), ("DhQ-l_1", ""))

    def test_login_and_challenge_urls_are_recognised(self):
        self.assertIn("đăng nhập", instagram_uploader.instagram_page_problem("https://www.instagram.com/accounts/login/"))
        self.assertIn("xác minh", instagram_uploader.instagram_page_problem("https://www.instagram.com/challenge/"))
        self.assertEqual(instagram_uploader.instagram_page_problem("https://www.instagram.com/"), "")

    def test_the_button_names_match_in_each_language(self):
        for text in ("Next", "Tiếp", "下一步"):
            self.assertTrue(instagram_uploader.NEXT_RE.match(text), text)
        for text in ("Share", "Chia sẻ", "分享"):
            self.assertTrue(instagram_uploader.SHARE_RE.match(text), text)
        self.assertFalse(instagram_uploader.SHARE_RE.match("Share to Facebook"))

    def test_the_create_icon_is_found_under_each_label_instagram_has_used(self):
        for label in ("New post", "Create", "Post", "Tạo", "Bài viết"):
            self.assertTrue(instagram_uploader.CREATE_LABEL_RE.match(label), label)
        self.assertFalse(instagram_uploader.CREATE_LABEL_RE.match("Posts"))
        self.assertFalse(instagram_uploader.CREATE_LABEL_RE.match("Bài viết gợi ý"))


@unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
class InstagramUploaderInBrowserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        patcher = patch.object(live_view, "live_dir", return_value=Path(folder.name) / "live")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.profile = {"id": "1", "instagram": {"enabled": True}, "browser": {"provider": "local_chromium"}}
        self.posted = []

    async def _serve(self, harness, configure, *, home=FAKE_HOME, response_delay=0):
        async def handler(route, request):
            if "/api/v1/media/configure" in request.url:
                self.posted.append(request.post_data)
                if configure is None:
                    await route.abort()
                    return
                if response_delay:
                    await asyncio.sleep(response_delay)
                status, body = configure
                await route.fulfill(status=status, content_type="application/json", body=json.dumps(body))
                return
            await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=home)

        await harness.route("https://www.instagram.com/**", handler)

    async def test_shares_the_reel_and_records_its_address(self):
        video = fake_video(self.dir)
        self.profile["_runtime_caption"] = "Chú thích thử #relay"
        async with Harness(MODULE) as harness:
            await self._serve(harness, (200, {"status": "ok", "media": {"code": "Cabc123"}}))
            ok = await instagram_uploader.InstagramUploader().upload(video, video_with(), self.profile)
        self.assertTrue(ok)
        self.assertEqual(len(self.posted), 1)  # one click, one share
        self.assertIn("Chú thích thử #relay", self.posted[0])
        self.assertEqual(self.profile[POST_URL_KEY], "https://www.instagram.com/reel/Cabc123/")

    async def test_waits_for_the_address_when_the_success_dialog_appears_first(self):
        video = fake_video(self.dir)
        home = FAKE_HOME.replace("'Sharing'", "'Đã chia sẻ'")
        async with Harness(MODULE) as harness:
            await self._serve(
                harness,
                (200, {"status": "ok", "media": {"shortcode": "Clate123"}}),
                home=home,
                response_delay=0.9,
            )
            ok = await instagram_uploader.InstagramUploader().upload(video, video_with(), self.profile)
        self.assertTrue(ok)
        self.assertEqual(len(self.posted), 1)
        self.assertEqual(self.profile[POST_URL_KEY], "https://www.instagram.com/reel/Clate123/")

    async def test_can_use_the_address_in_the_success_dialog(self):
        video = fake_video(self.dir)
        home = FAKE_HOME.replace(
            "$('result').innerText = 'Sharing';",
            """$('result').innerHTML = 'Đã chia sẻ <a href="https://example.com/reel/wrong/">Khác</a> <a href="/reel/Cview123/?ref=share">Xem Reel</a>';""",
        )
        async with Harness(MODULE) as harness:
            await self._serve(harness, (200, {"status": "ok"}), home=home)
            ok = await instagram_uploader.InstagramUploader().upload(video, video_with(), self.profile)
        self.assertTrue(ok)
        self.assertEqual(self.profile[POST_URL_KEY], "https://www.instagram.com/reel/Cview123/")

    async def test_a_failed_configure_is_a_failure_not_unconfirmed(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self._serve(harness, (200, {"status": "fail", "message": "Video bị từ chối"}))
            ok = await instagram_uploader.InstagramUploader().upload(video, video_with(), self.profile)
        self.assertFalse(ok)
        self.assertIn("Video bị từ chối", self.profile[UPLOAD_ERROR_KEY])

    async def test_a_limit_message_becomes_a_limit(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self._serve(harness, (200, {"status": "fail", "message": "You've reached the daily limit"}))
            with self.assertRaises(UploadLimitReached):
                await instagram_uploader.InstagramUploader().upload(video, video_with(), self.profile)

    async def test_no_answer_after_share_is_unconfirmed(self):
        video = fake_video(self.dir)
        with patch.object(instagram_uploader, "CONFIRM_SECONDS", 3):
            async with Harness(MODULE) as harness:
                await self._serve(harness, None)
                with self.assertRaises(UploadUnconfirmed):
                    await instagram_uploader.InstagramUploader().upload(video, video_with(), self.profile)

    async def test_a_signed_out_account_fails_with_a_clear_reason(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            async def handler(route, request):
                await route.fulfill(
                    status=200, content_type="text/html; charset=utf-8",
                    body="<html><body><script>history.replaceState({}, '', '/accounts/login/')</script>x</body></html>",
                )

            await harness.route("https://www.instagram.com/**", handler)
            ok = await instagram_uploader.InstagramUploader().upload(video, video_with(), self.profile)
        self.assertFalse(ok)
        self.assertIn("đăng nhập", self.profile[UPLOAD_ERROR_KEY])

    async def test_videos_that_reels_cannot_take_are_skipped(self):
        video = fake_video(self.dir)
        for seconds in (1, 20 * 60):
            with self.assertRaises(UploadSkipped):
                await instagram_uploader.InstagramUploader().upload(video, video_with(seconds=seconds), self.profile)
        not_mp4 = fake_video(self.dir, "clip.avi")
        with self.assertRaises(UploadSkipped):
            await instagram_uploader.InstagramUploader().upload(not_mp4, video_with(), self.profile)


if __name__ == "__main__":
    unittest.main()
