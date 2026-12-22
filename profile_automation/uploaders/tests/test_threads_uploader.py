import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from profile_automation.commenters import base as comment_base
from profile_automation.commenters import threads as threads_commenter
from profile_automation.commenters.base import Comment, CommentBlocked, CommentUnavailable
from profile_automation.uploaders import post_removal, threads_uploader
from profile_automation.uploaders.base_uploader import (
    POST_URL_KEY,
    UPLOAD_ERROR_KEY,
    UploadLimitReached,
    UploadSkipped,
    UploadUnconfirmed,
)
from profile_automation.uploaders.photo_post import IMAGES_KEY
from profile_automation.uploaders.tests.browser_harness import Harness, browser_executable, fake_video
from profile_automation.uploaders.text_limits import THREADS_TEXT_LIMIT, build_threads_text
from profile_automation.watchers.douyin_video import DouyinVideo
from services.browser import live_view

MODULE = "profile_automation.uploaders.async_base"
CODE = "DhQl4Tvibcr"
SITE = "https://www.threads.com"

# Laid out like the live composer: the file goes out on attach, "Post" closes the dialog at once, and the page then
# asks configure again while Threads is still transcoding.
COMPOSER = """<!doctype html><html><body>
<div role="dialog"><h1>New thread</h1>
  <input type="search" aria-label="Add a topic">
  <div contenteditable="true" role="textbox" style="min-height:40px"></div>
  <input type="file" multiple accept="image/jpeg,image/png,video/mp4" hidden>
  <div id="previews"></div>
  <div role="button">Add to thread</div>
  <div role="button" id="post">Post</div><div role="button">Schedule</div>
</div>
<div role="status" id="toast"></div>
<script>
  const dialog = document.querySelector('[role=dialog]'), box = document.querySelector('[contenteditable]');
  const files = document.querySelector('input[type=file]');
  files.addEventListener('change', async () => {
    for (const file of files.files) {
      const video = file.type.startsWith('video/');
      const node = document.createElement(video ? 'video' : 'img');
      node.src = URL.createObjectURL(file);
      document.getElementById('previews').append(node);
      await fetch(`/rupload_ig${video ? 'video' : 'photo'}/fb_uploader_1`, {method: 'POST', body: 'x'});
    }
  });
  document.getElementById('post').onclick = async () => {
    const body = JSON.stringify({text: box.innerText, files: files.files.length});
    dialog.remove();
    for (let n = 0; n < 5; n++) {
      const answer = await fetch('/api/v1/media/configure_text_post_app_feed/', {method: 'POST', body});
      if (answer.status !== 202 && answer.status < 500) return;
      await new Promise(done => setTimeout(done, 300));
    }
  };
</script></body></html>"""

TRANSCODING = (202, {"message": "Transcode not finished yet.", "status": "fail"})
POSTED = (200, {"media": {"code": CODE, "user": {"username": "relay_test"}}, "status": "ok"})


def a_video(seconds=30):
    return DouyinVideo(
        aweme_id="777", share_url="", desc="Xin chào #relay", create_time=0, duration_ms=seconds * 1000,
        like_count=0, play_count=0, author_uid="1", author_nickname="n",
    )


class ThreadsHelperTests(unittest.TestCase):
    def test_the_text_stays_within_500_characters(self):
        self.assertEqual(build_threads_text("xin chào"), "xin chào")
        self.assertLessEqual(len(build_threads_text("chữ dài " * 200)), THREADS_TEXT_LIMIT)

    def test_a_transcoding_answer_is_not_a_failure(self):
        read = threads_uploader.post_from_configure
        self.assertEqual(read(*TRANSCODING), ("", "", ""))
        self.assertEqual(read(*POSTED), (CODE, "relay_test", ""))
        self.assertEqual(read(400, {"message": "feedback_required", "status": "fail"}), ("", "", "feedback_required"))
        self.assertEqual(read(503, None), ("", "", ""))

    def test_only_a_posts_own_address_is_a_post_url(self):
        address = f"{SITE}/@a.b_1/post/{CODE}"
        for value in (address, address + "/", address + "?xmt=1", f"/@a.b_1/post/{CODE}", address.replace(".com", ".net")):
            self.assertEqual(threads_uploader.threads_post_url(value), address)
            self.assertEqual(post_removal.post_key("threads", value), CODE)
        for value in ("", f"{SITE}/@a", f"https://evil.example/@a/post/{CODE}", f"http://www.threads.com/@a/post/{CODE}"):
            self.assertEqual(threads_uploader.threads_post_url(value), "")
            self.assertEqual(post_removal.post_key("threads", value), "")

    def test_login_and_challenge_addresses_are_recognised(self):
        problem = threads_uploader.threads_page_problem
        self.assertIn("đăng nhập", problem(f"{SITE}/login?next=x"))
        self.assertIn("xác minh", problem(f"{SITE}/challenge/1"))
        self.assertEqual(problem(f"{SITE}/intent/post"), "")
        self.assertEqual(problem(f"{SITE}/@login/post/{CODE}"), "")


@unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
class ThreadsUploaderInBrowserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        patcher = patch.object(live_view, "live_dir", return_value=Path(folder.name) / "live")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.profile = {"id": "1", "threads": {"enabled": True}, "browser": {"provider": "local_chromium"}}
        self.sent: list[dict] = []

    async def _upload(self, *answers, home=COMPOSER, upload_status=200, path=None):
        """Upload against the fake site, which gives ``answers`` in turn (the last one again and again)."""
        queue = list(answers)

        async def handler(route, request):
            if "/api/v1/media/configure_text" in request.url:
                self.sent.append(json.loads(request.post_data))
                answer = queue.pop(0) if len(queue) > 1 else queue[0]
                if answer is None:
                    await route.abort()
                    return
                await route.fulfill(status=answer[0], content_type="application/json", body=json.dumps(answer[1]))
            elif "/rupload_ig" in request.url:
                await route.fulfill(status=upload_status, content_type="application/json", body='{"status":"ok"}')
            else:
                await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=home)

        async with Harness(MODULE) as harness:
            await harness.route(f"{SITE}/**", handler)
            path = path or fake_video(self.dir)
            return await threads_uploader.ThreadsUploader().upload(path, a_video(), self.profile)

    async def test_waits_out_the_transcoding_and_posts_once(self):
        self.profile["_runtime_caption"] = "Tiêu đề thử\ndòng hai #relay"
        ok = await self._upload(TRANSCODING, TRANSCODING, POSTED)
        self.assertTrue(ok)
        self.assertEqual(self.profile[POST_URL_KEY], f"{SITE}/@relay_test/post/{CODE}")
        self.assertEqual(len(self.sent), 3)
        self.assertIn("dòng hai #relay", self.sent[0]["text"])

    async def test_posts_every_photo_of_a_set(self):
        from PIL import Image

        photos = []
        for index in range(3):
            photo = Path(self.dir) / f"{index}.png"
            Image.new("RGB", (640, 800), (index * 60, 90, 120)).save(photo)
            photos.append(str(photo))
        self.profile[IMAGES_KEY] = photos
        self.assertTrue(await self._upload(POSTED, path=photos[0]))
        self.assertEqual([item["files"] for item in self.sent], [3])

    async def test_a_limit_answer_is_a_limit(self):
        with patch.object(threads_uploader, "REFUSAL_SECONDS", 0.5), self.assertRaises(UploadLimitReached):
            await self._upload((400, {"message": "You've reached your limit", "status": "fail"}))

    async def test_a_refusal_fails_with_its_reason(self):
        with patch.object(threads_uploader, "REFUSAL_SECONDS", 0.5):
            ok = await self._upload((400, {"message": "feedback_required", "status": "fail"}))
        self.assertFalse(ok)
        self.assertIn("feedback_required", self.profile[UPLOAD_ERROR_KEY])

    async def test_no_answer_after_the_click_is_unconfirmed(self):
        with patch.object(threads_uploader, "CONFIRM_SECONDS", 3), patch.object(
            threads_uploader, "upload_budget", return_value=20
        ) as budget:
            budget.side_effect = lambda _size: 20 if not self.sent else 0
            with self.assertRaises(UploadUnconfirmed):
                await self._upload(None)

    async def test_a_refused_file_never_reaches_the_post_button(self):
        ok = await self._upload(POSTED, upload_status=413)
        self.assertFalse(ok)
        self.assertEqual(self.sent, [])
        self.assertIn("413", self.profile[UPLOAD_ERROR_KEY])

    async def test_a_signed_out_account_is_reported(self):
        page = "<html><body><script>if (location.pathname !== '/login') location.replace('/login')</script></body></html>"
        ok = await self._upload(POSTED, home=page)
        self.assertFalse(ok)
        self.assertEqual(self.sent, [])
        self.assertIn("đăng nhập", self.profile[UPLOAD_ERROR_KEY])

    async def test_a_video_over_the_length_limit_is_skipped(self):
        with self.assertRaises(UploadSkipped):
            await threads_uploader.ThreadsUploader().upload(fake_video(self.dir), a_video(400), self.profile)


def post_node(code, user, text, **info):
    return {
        "code": code, "taken_at": 1797960590, "caption": {"text": text},
        "user": {"username": user, "full_name": user.title()}, "text_post_app_info": info,
    }


def connection(*nodes):
    return {"edges": [{"node": node} for node in nodes]}


def html(body, data=None):
    block = f'<script type="application/json">{json.dumps(data)}</script>' if data else ""
    return f"<!doctype html><html><body>{block}{body}</body></html>"


def post_page(replies=True, box="Reply to me_shop..."):
    info = {
        "self_thread": {"posts": connection(post_node("SELF", "me_shop", "phần hai"))},
        "direct_replies": connection(
            {"posts": connection(post_node("AAA", "khach", "giá bao nhiêu"), post_node("BBB", "me_shop", "inbox nhé"))},
            {"posts": connection(post_node("CCC", "khach2", "đẹp quá"))},
        ),
    }
    return html(
        f"""<div data-pressable-container="true"><a href="/@me_shop/post/{CODE}"><time datetime="x">1h</time></a>
          <div role="button" aria-haspopup="menu" id="more">More</div><div role="button">Like</div>
          <div role="button" aria-haspopup="menu" aria-label="Sort">Top</div></div>
        <div><div class="bar"><div contenteditable="true" role="textbox" aria-placeholder="{box}" style="min-height:30px"></div>
          <div role="button">Expand</div><div role="button" id="send">Reply</div></div></div>
        <script>
          document.getElementById('send').onclick = () => fetch('/api/v1/media/configure_text_only_post/',
            {{method: 'POST', body: document.querySelector('[contenteditable]').innerText}});
          document.getElementById('more').onclick = () => document.body.insertAdjacentHTML('beforeend',
            '<div role="menu"><div role="menuitem">Save</div>' + (window.other ? '' :
            '<div role="menuitem" onclick="ask()">Delete</div>') + '</div>');
          function ask() {{ document.body.insertAdjacentHTML('beforeend', '<div role="dialog"><h2>Delete post?</h2>'
            + '<div role="button" onclick="gone()">Delete</div><div role="button">Cancel</div></div>'); }}
          function gone() {{ fetch('/api/graphql', {{method: 'POST',
            headers: {{'x-fb-friendly-name': 'useBarcelonaDeletePostWWWMutation'}}}}); }}
        </script>""",
        {"data": {"media": post_node(CODE, "me_shop", "bài", **(info if replies else {}))}},
    )


@unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
class ThreadsPagesTests(unittest.IsolatedAsyncioTestCase):
    """Comments and post removal, on pages laid out like the live ones."""

    async def asyncSetUp(self):
        quick = patch.object(threads_commenter, "pause", lambda *_: asyncio.sleep(0.05))
        quick.start()
        self.addCleanup(quick.stop)
        typing = patch.object(comment_base, "pause", lambda *_: asyncio.sleep(0.01))
        typing.start()
        self.addCleanup(typing.stop)
        self.harness = Harness(MODULE)
        await self.harness.__aenter__()
        self.addAsyncCleanup(self.harness.__aexit__, None, None, None)
        self.pages = {f"/@me_shop/post/{CODE}": post_page()}
        self.answer = POSTED
        self.replied: list[str] = []
        self.deleted = True

        async def handler(route, request):
            path = request.url.removeprefix(SITE).split("?")[0]
            if "configure_text" in path:
                self.replied.append(request.post_data)
                await route.fulfill(status=self.answer[0], content_type="application/json", body=json.dumps(self.answer[1]))
            elif path == "/api/graphql":
                body = {"data": {"data": {"did_delete": self.deleted}}}
                await route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
            else:
                body = self.pages.get(path, html("nothing"))
                await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)

        await self.harness.route(f"{SITE}/**", handler)
        self.page = await self.harness.context.new_page()
        self.commenter = threads_commenter.ThreadsCommenter()
        self.post = f"{SITE}/@me_shop/post/{CODE}"

    async def test_reads_replies_with_their_parent_and_owner(self):
        rows = await self.commenter.read_comments(self.page, self.post, 30, "me_shop")
        found = {row.id: (row.author_id, row.is_reply, row.parent_id, row.mine) for row in rows}
        self.assertEqual(found, {
            "SELF": ("me_shop", False, "", True),
            "AAA": ("khach", False, "", False),
            "BBB": ("me_shop", True, "AAA", True),
            "CCC": ("khach2", False, "", False),
        })

    async def test_the_rest_of_someone_elses_thread_is_not_a_comment(self):
        rows = await self.commenter.read_comments(self.page, self.post, 30, "toi")
        self.assertNotIn("SELF", [row.id for row in rows])

    async def test_sends_once_and_returns_the_replys_address(self):
        submits = []
        out = await self.commenter.send(self.page, self.post, "cảm ơn bạn", on_submit=lambda: submits.append(1))
        self.assertTrue(out.ok)
        self.assertEqual((out.comment_id, len(submits), len(self.replied)), (CODE, 1, 1))
        self.assertIn("cảm ơn bạn", self.replied[0])

    async def test_a_reply_goes_out_from_the_comments_own_page(self):
        self.pages["/@khach/post/AAA"] = post_page(box="Reply to khach...").replace(CODE, "AAA")
        target = Comment(id="AAA", post_url=self.post, text="giá", author_id="khach")
        self.assertTrue((await self.commenter.send(self.page, self.post, "dạ", reply_to=target)).ok)
        self.assertTrue(self.page.url.endswith("/@khach/post/AAA"))

    async def test_nothing_is_typed_into_a_box_that_answers_someone_else(self):
        self.pages[f"/@me_shop/post/{CODE}"] = post_page(box="Reply to khach...")
        with self.assertRaises(CommentUnavailable):
            await self.commenter.send(self.page, self.post, "dạ")
        self.assertEqual(self.replied, [])

    async def test_a_restricted_account_stops_the_comments(self):
        self.answer = (400, {"message": "feedback_required", "status": "fail"})
        with self.assertRaises(CommentBlocked) as raised:
            await self.commenter.send(self.page, self.post, "dạ")
        self.assertEqual(raised.exception.kind, "restricted")

    async def test_a_signed_out_page_is_recognised(self):
        self.pages["/"] = html('<a href="/login">Log in</a>')
        with self.assertRaises(CommentBlocked) as raised:
            await self.commenter.own_account(self.page)
        self.assertEqual(raised.exception.kind, "login")

    async def test_lists_only_the_accounts_own_posts(self):
        threads = connection(
            {"thread_items": [{"post": post_node("P1", "me_shop", "một", direct_reply_count=3)}]},
            {"thread_items": [{"post": post_node("P2", "nguoi_khac", "đăng lại")}]},
        )
        self.pages["/@me_shop"] = html("profile", {"data": {"mediaData": threads}})
        posts = await self.commenter.list_posts(self.page, f"{SITE}/@me_shop")
        self.assertEqual([(post.id, post.comments, post.url) for post in posts], [("P1", 3, f"{SITE}/@me_shop/post/P1")])

    async def test_search_reads_the_result_list(self):
        found = connection({"thread": {"thread_items": [{"post": post_node("S1", "ai_do", "mèo")}]}})
        self.pages["/search"] = html("results", {"data": {"searchResults": found}})
        posts = await self.commenter.search_posts(self.page, "mèo con")
        self.assertEqual([post.url for post in posts], [f"{SITE}/@ai_do/post/S1"])

    async def test_a_confirmed_delete_returns(self):
        await post_removal.remove_post(self.page, "threads", self.post)
        self.assertEqual([url for method, url in self.harness.requests if method == "POST"], [f"{SITE}/api/graphql"])

    async def test_someone_elses_post_has_no_delete_entry(self):
        self.pages[f"/@me_shop/post/{CODE}"] = post_page().replace("<body>", "<body><script>window.other = 1</script>")
        with patch.object(post_removal, "MENU_SECONDS", 1), patch.object(
            post_removal._one, "__defaults__", (1, False)
        ), self.assertRaisesRegex(post_removal.PostRemovalError, "mục Xoá"):
            await post_removal.remove_post(self.page, "threads", self.post)


if __name__ == "__main__":
    unittest.main()
