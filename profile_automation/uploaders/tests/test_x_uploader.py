import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from profile_automation.uploaders import x_uploader
from profile_automation.uploaders.base_uploader import (
    POST_URL_KEY,
    UPLOAD_ERROR_KEY,
    UploadLimitReached,
    UploadSkipped,
    UploadUnconfirmed,
)
from profile_automation.uploaders.tests.browser_harness import Harness, browser_executable, fake_video
from profile_automation.uploaders.text_limits import (
    X_TWEET_LIMIT,
    build_x_text,
    trim_to_x_limit,
    x_weighted_length,
)
from profile_automation.watchers.douyin_video import DouyinVideo
from services.browser import live_view

MODULE = "profile_automation.uploaders.async_base"

FAKE_HOME = """<!doctype html><html><body>
<nav>
  <button data-testid="SideNav_AccountSwitcher_Button">me</button>
  <a href="#" data-testid="SideNav_NewTweet_Button" id="newpost">Post</a>
</nav>
<div id="composer" hidden>
  <div data-testid="tweetTextarea_0" role="textbox" contenteditable="true" style="min-height:40px;border:1px solid"></div>
  <input type="file" data-testid="fileInput" accept="video/mp4,video/quicktime,image/*">
  <div data-testid="attachments"></div>
  <button data-testid="tweetButton" aria-disabled="true">Post</button>
</div>
<script>
  const box = document.querySelector('[data-testid="tweetTextarea_0"]');
  const btn = document.querySelector('[data-testid="tweetButton"]');
  const att = document.querySelector('[data-testid="attachments"]');
  let busy = false;
  document.getElementById('newpost').onclick = e => { e.preventDefault(); document.getElementById('composer').hidden = false; };
  function refresh() { btn.setAttribute('aria-disabled', (!box.innerText.trim() || busy) ? 'true' : 'false'); }
  box.addEventListener('input', refresh);
  document.querySelector('input[type=file]').addEventListener('change', () => {
    busy = true; refresh();
    att.innerHTML = '<div role="progressbar" aria-valuenow="10"></div>';
    setTimeout(() => { att.innerHTML = '<video></video>'; busy = false; refresh(); }, 900);
  });
  btn.addEventListener('click', async () => {
    if (btn.getAttribute('aria-disabled') === 'true') return;
    window.__posted = box.innerText;
    await fetch('/i/api/graphql/abc123/CreateTweet', {method: 'POST', body: JSON.stringify({text: box.innerText})});
  });
</script></body></html>"""


def create_tweet_ok(rest_id="1900000000000000001", name="relay_test"):
    return {"data": {"create_tweet": {"tweet_results": {"result": {
        "rest_id": rest_id,
        "core": {"user_results": {"result": {"legacy": {"screen_name": name}}}},
    }}}}}


def video_with(directory, seconds=30, desc="Xin chào #relay"):
    return DouyinVideo(
        aweme_id="777", share_url="", desc=desc, create_time=0, duration_ms=seconds * 1000,
        like_count=0, play_count=0, author_uid="1", author_nickname="n",
    )


class XTextTests(unittest.TestCase):
    def test_links_count_23_and_cjk_counts_2(self):
        self.assertEqual(x_weighted_length("a" * 10), 10)
        self.assertEqual(x_weighted_length("你好"), 4)
        self.assertEqual(x_weighted_length("xem https://example.com/a/very/long/path?x=1 nhé"), 4 + 23 + 4)

    def test_long_text_is_cut_within_the_limit_with_an_ellipsis(self):
        cut = trim_to_x_limit("từ " * 300)
        self.assertLessEqual(x_weighted_length(cut), X_TWEET_LIMIT)
        self.assertTrue(cut.endswith("…"))

    def test_a_link_is_never_cut_in_half(self):
        # A link always weighs 23, however long it is: 258 + space + 23 = 282 does not fit, so the link goes whole.
        text = "a" * 258 + " https://example.com/" + "b" * 80
        cut = trim_to_x_limit(text)
        self.assertNotIn("https", cut)
        self.assertLessEqual(x_weighted_length(cut), X_TWEET_LIMIT)
        # ...and a long link that does fit is kept whole.
        fits = "a" * 200 + " https://example.com/" + "b" * 80
        self.assertEqual(trim_to_x_limit(fits), fits)

    def test_a_trailing_hashtag_gets_a_space_to_close_the_suggestion_list(self):
        self.assertEqual(build_x_text("hay #relay"), "hay #relay ")
        self.assertEqual(build_x_text("hay #relay xong"), "hay #relay xong")


class XPayloadTests(unittest.TestCase):
    def test_reads_the_post_id_and_author(self):
        self.assertEqual(x_uploader.post_id_from_create_payload(create_tweet_ok()), ("1900000000000000001", "relay_test"))
        self.assertEqual(x_uploader.post_id_from_create_payload({"data": {}}), ("", ""))

    def test_error_codes_map_to_the_pipeline_exceptions(self):
        limit = x_uploader.classify_create_error(200, {"errors": [{"code": 344, "message": "daily"}]})
        self.assertIsInstance(limit, UploadLimitReached)
        dup = x_uploader.classify_create_error(403, {"errors": [{"code": 187, "message": "dup"}]})
        self.assertIsInstance(dup, x_uploader.XPostRejected)
        self.assertIsNone(x_uploader.classify_create_error(200, {"data": {}}))

    def test_login_and_challenge_urls_are_recognised(self):
        self.assertIn("đăng nhập", x_uploader.x_page_problem("https://x.com/i/flow/login"))
        self.assertIn("xác minh", x_uploader.x_page_problem("https://x.com/account/access"))
        self.assertEqual(x_uploader.x_page_problem("https://x.com/home"), "")


@unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
class XUploaderInBrowserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        patcher = patch.object(live_view, "live_dir", return_value=Path(folder.name) / "live")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.profile = {"id": "1", "x": {"enabled": True}, "browser": {"provider": "local_chromium"}}

    async def _serve(self, harness, create_response, *, home=FAKE_HOME):
        async def handler(route, request):
            url = request.url
            if url.endswith("/CreateTweet"):
                if create_response is None:
                    await route.abort()
                    return
                status, body = create_response
                await route.fulfill(status=status, content_type="application/json", body=json.dumps(body))
                return
            await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=home)

        await harness.route("https://x.com/**", handler)

    async def test_posts_the_video_and_records_the_post_url(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self._serve(harness, (200, create_tweet_ok()))
            ok = await x_uploader.XUploader().upload(video, video_with(self.dir), self.profile)
            posted = [r for r in harness.requests if r[1].endswith("/CreateTweet")]
        self.assertTrue(ok)
        self.assertEqual(len(posted), 1)  # one click, one post: never a double post
        self.assertEqual(self.profile[POST_URL_KEY], "https://x.com/relay_test/status/1900000000000000001")

    async def test_the_caption_reaches_the_post_box(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self._serve(harness, (200, create_tweet_ok()))
            bodies = []

            async def spy(route, request):
                if request.url.endswith("/CreateTweet"):
                    bodies.append(request.post_data)
                    await route.fulfill(status=200, content_type="application/json", body=json.dumps(create_tweet_ok()))
                else:
                    await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=FAKE_HOME)

            await harness.context.unroute("https://x.com/**")
            await harness.route("https://x.com/**", spy)
            self.profile["_runtime_caption"] = "Tiêu đề thử #relay"
            ok = await x_uploader.XUploader().upload(video, video_with(self.dir), self.profile)
        self.assertTrue(ok)
        self.assertIn("Tiêu đề thử #relay", bodies[0])

    async def test_a_daily_limit_answer_is_a_limit_not_a_failure(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self._serve(harness, (200, {"errors": [{"code": 344, "message": "limit"}]}))
            with self.assertRaises(UploadLimitReached):
                await x_uploader.XUploader().upload(video, video_with(self.dir), self.profile)

    async def test_a_rejected_post_fails_with_the_reason_and_is_not_unconfirmed(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self._serve(harness, (403, {"errors": [{"code": 187, "message": "duplicate"}]}))
            ok = await x_uploader.XUploader().upload(video, video_with(self.dir), self.profile)
        self.assertFalse(ok)
        self.assertIn("trùng", self.profile[UPLOAD_ERROR_KEY])

    async def test_no_answer_after_the_click_is_unconfirmed(self):
        video = fake_video(self.dir)
        with patch.object(x_uploader, "CONFIRM_SECONDS", 3):
            async with Harness(MODULE) as harness:
                await self._serve(harness, None)
                with self.assertRaises(UploadUnconfirmed):
                    await x_uploader.XUploader().upload(video, video_with(self.dir), self.profile)

    async def test_a_signed_out_account_fails_before_anything_is_typed(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            async def handler(route, request):
                if request.url.endswith("/home"):
                    await route.fulfill(
                        status=200, content_type="text/html; charset=utf-8",
                        body="<html><body><script>location.replace('/i/flow/login')</script></body></html>",
                    )
                else:
                    await route.fulfill(status=200, content_type="text/html; charset=utf-8", body="<html><body>login</body></html>")

            await harness.route("https://x.com/**", handler)
            ok = await x_uploader.XUploader().upload(video, video_with(self.dir), self.profile)
        self.assertFalse(ok)
        self.assertIn("đăng nhập", self.profile[UPLOAD_ERROR_KEY])

    async def test_cloudflare_challenge_reports_captcha_instead_of_a_timeout(self):
        video = fake_video(self.dir)
        async with Harness(MODULE) as harness:
            await self._serve(harness, (200, create_tweet_ok()), home="<html><body><h1>Thực hiện xác minh bảo mật</h1><p>Xác minh bạn là con người</p></body></html>")
            ok = await x_uploader.XUploader().upload(video, video_with(self.dir), self.profile)
            posted = [r for r in harness.requests if r[1].endswith("/CreateTweet")]
        self.assertFalse(ok)
        self.assertIn("CAPTCHA", self.profile[UPLOAD_ERROR_KEY])
        self.assertEqual(live_view.snapshot()[0]["error"], self.profile[UPLOAD_ERROR_KEY])
        self.assertEqual(posted, [])

    async def _upload_on(self, home):
        """Upload on a page of our own; returns (ok, bodies of what was posted)."""
        video, bodies = fake_video(self.dir), []

        async def handler(route, request):
            if request.url.endswith("/CreateTweet"):
                bodies.append(json.loads(request.post_data)["text"])
                await route.fulfill(status=200, content_type="application/json", body=json.dumps(create_tweet_ok()))
            else:
                await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=home)

        async with Harness(MODULE) as harness:
            await harness.route("https://x.com/**", handler)
            self.profile["_runtime_caption"] = "Tiêu đề thử #relay"
            ok = await x_uploader.XUploader().upload(video, video_with(self.dir), self.profile)
        return ok, bodies

    async def test_the_dialog_composer_wins_over_the_inline_one_under_it(self):
        inline = '<div id="inline"><div data-testid="tweetTextarea_0" role="textbox" contenteditable="true">x</div></div>'
        home = FAKE_HOME.replace('<div id="composer" hidden>', inline + '<div id="composer" role="dialog" hidden style="position:fixed;inset:0;background:#fff">')
        home = home.replace("document.querySelector('[data-testid=\"tweetTextarea_0\"]')", "document.querySelector('#composer [data-testid=\"tweetTextarea_0\"]')")
        ok, bodies = await self._upload_on(home)
        self.assertTrue(ok)
        self.assertEqual([body.strip() for body in bodies], ["Tiêu đề thử #relay"])

    async def test_a_composer_that_vanishes_while_typing_is_opened_again(self):
        home = FAKE_HOME.replace("function refresh()", """let dropped = false;
  box.addEventListener('focus', () => { if (!dropped) { dropped = true; document.getElementById('composer').hidden = true; } });
  function refresh()""")
        ok, bodies = await self._upload_on(home)
        self.assertTrue(ok)
        self.assertEqual([body.strip() for body in bodies], ["Tiêu đề thử #relay"])

    async def test_a_box_that_refuses_the_text_fails_soon_and_posts_nothing(self):
        home = FAKE_HOME.replace("box.addEventListener('input', refresh);", "box.addEventListener('beforeinput', e => e.preventDefault());")
        ok, bodies = await self._upload_on(home)
        self.assertFalse(ok)
        self.assertEqual(bodies, [])
        self.assertIn("không nhận đủ nội dung", self.profile[UPLOAD_ERROR_KEY])

    async def test_a_dialog_over_the_post_button_stops_the_post(self):
        home = FAKE_HOME.replace("</body>", """<div id="cover" hidden style="position:fixed;inset:0;background:#eee">Unlock more</div>
<script>document.querySelector('input[type=file]').addEventListener('change', () => { document.getElementById('cover').hidden = false; });</script></body>""")
        with patch.object(x_uploader, "COVERED_SECONDS", 1):
            ok, bodies = await self._upload_on(home)
        self.assertFalse(ok)
        self.assertEqual(bodies, [])
        self.assertIn("che nút Post", self.profile[UPLOAD_ERROR_KEY])

    async def test_a_restricted_account_notice_stops_before_typing_but_a_post_about_it_does_not(self):
        notice = "Your account has been locked."
        ok, bodies = await self._upload_on(FAKE_HOME.replace("<nav>", f'<div role="alert">{notice}</div><nav>'))
        self.assertFalse(ok)
        self.assertEqual(bodies, [])
        self.assertIn("bị khóa", self.profile[UPLOAD_ERROR_KEY])
        ok, bodies = await self._upload_on(FAKE_HOME.replace("<nav>", f"<article>{notice}</article><nav>"))
        self.assertTrue(ok)

    async def test_a_video_longer_than_the_account_limit_is_skipped(self):
        video = fake_video(self.dir)
        with self.assertRaises(UploadSkipped):
            await x_uploader.XUploader().upload(video, video_with(self.dir, seconds=200), self.profile)

    async def test_a_premium_account_can_raise_the_length_limit(self):
        video = fake_video(self.dir)
        self.profile["x"]["max_video_seconds"] = 600
        async with Harness(MODULE) as harness:
            await self._serve(harness, (200, create_tweet_ok()))
            ok = await x_uploader.XUploader().upload(video, video_with(self.dir, seconds=200), self.profile)
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
