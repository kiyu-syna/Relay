import asyncio
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

from profile_automation.uploaders import async_base
from profile_automation.uploaders.async_base import AsyncUploader, UploadContext, UploadWatch, upload_budget
from profile_automation.uploaders.base_uploader import (
    POST_URL_KEY,
    UPLOAD_ERROR_KEY,
    UploadLimitReached,
    UploadSkipped,
    UploadUnconfirmed,
)
from profile_automation.watchers.douyin_video import DouyinVideo
from services.browser import live_view


class FakePage:
    def __init__(self):
        self.closed = False
        self.handlers = {}

    def on(self, event, handler):
        self.handlers.setdefault(event, []).append(handler)

    def remove_listener(self, event, handler):
        if handler in self.handlers.get(event, []):
            self.handlers[event].remove(handler)

    async def emulate_media(self, **_):
        pass

    def is_closed(self):
        return self.closed

    async def close(self):
        self.closed = True


class FakeSession:
    def __init__(self):
        self.pages = []

    async def new_page(self):
        page = FakePage()
        self.pages.append(page)
        return page


def make_video():
    return DouyinVideo(
        aweme_id="55", share_url="", desc="mô tả gốc", create_time=0, duration_ms=10000,
        like_count=0, play_count=0, author_uid="1", author_nickname="n",
    )


class Demo(AsyncUploader):
    platform = "demo"
    label = "Demo"
    entry_url = "https://demo.test/"
    behaviour = None  # async callable(ctx, path) -> str

    async def publish(self, ctx, upload_path):
        return await type(self).behaviour(ctx, upload_path)


class AsyncUploaderContractTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        self.video_path = os.path.join(self.dir, "v.mp4")
        Path(self.video_path).write_bytes(b"x" * 100)
        self.session = FakeSession()
        self.connects = 0

        @asynccontextmanager
        async def fake_connect(*_a, **_k):
            self.connects += 1
            yield self.session

        self.diagnostics = []

        async def fake_diagnostic(**kwargs):
            self.diagnostics.append(kwargs)

        for target in (
            patch.object(async_base, "connected_browser_profile", fake_connect),
            patch.object(async_base, "arecord_browser_diagnostic", fake_diagnostic),
            patch.object(async_base, "attach_async_response_trace", lambda page: {}),
            patch.object(live_view, "live_dir", return_value=Path(self.dir) / "live"),
        ):
            target.start()
            self.addCleanup(target.stop)
        self.profile = {"id": "3", "demo": {"enabled": True}}

    async def run_demo(self, behaviour, **kwargs):
        Demo.behaviour = staticmethod(behaviour)
        return await Demo().upload(self.video_path, make_video(), self.profile)

    async def test_a_confirmed_post_is_a_success_and_its_tab_is_closed(self):
        async def ok(ctx, path):
            ctx.set_post_url("https://demo.test/p/1")
            return "ok"

        self.assertTrue(await self.run_demo(ok))
        self.assertEqual(self.profile[POST_URL_KEY], "https://demo.test/p/1")
        self.assertEqual(live_view.snapshot()[0]["post_url"], "https://demo.test/p/1")
        self.assertEqual(live_view.snapshot()[0]["total_steps"], Demo.total_steps)
        self.assertTrue(self.session.pages[0].closed)

    async def test_a_failure_before_the_click_is_false_with_a_reason_and_a_diagnostic(self):
        async def boom(ctx, path):
            raise RuntimeError("không thấy nút")

        self.assertFalse(await self.run_demo(boom))
        self.assertEqual(self.profile[UPLOAD_ERROR_KEY], "không thấy nút")
        self.assertEqual(live_view.snapshot()[0]["message"], "không thấy nút")
        self.assertEqual(live_view.snapshot()[0]["error"], "không thấy nút")
        self.assertEqual(len(self.diagnostics), 1)
        self.assertTrue(self.session.pages[0].closed)

    async def test_a_failure_after_the_click_is_unconfirmed_never_false(self):
        async def late(ctx, path):
            ctx.mark_submitted()
            raise RuntimeError("mất kết nối")

        with self.assertRaises(UploadUnconfirmed):
            await self.run_demo(late)

    async def test_sent_but_not_confirmed_is_unconfirmed(self):
        async def silent(ctx, path):
            ctx.mark_submitted()
            return ""

        with self.assertRaises(UploadUnconfirmed):
            await self.run_demo(silent)

    async def test_skip_and_limit_pass_through_and_set_no_error(self):
        async def skip(ctx, path):
            raise UploadSkipped("không hợp lệ")

        async def limit(ctx, path):
            raise UploadLimitReached("hết lượt")

        with self.assertRaises(UploadSkipped):
            await self.run_demo(skip)
        self.assertEqual(live_view.snapshot()[0]["error"], "không hợp lệ")
        with self.assertRaises(UploadLimitReached):
            await self.run_demo(limit)
        self.assertNotIn(UPLOAD_ERROR_KEY, self.profile)

    async def test_validation_errors_never_open_a_browser(self):
        class Strict(Demo):
            def validate(self, ctx):
                raise UploadSkipped("quá dài")

        with self.assertRaises(UploadSkipped):
            await Strict().upload(self.video_path, make_video(), self.profile)
        self.assertEqual(self.connects, 0)

    async def test_a_missing_file_fails_without_a_browser(self):
        Demo.behaviour = staticmethod(lambda ctx, path: None)
        ok = await Demo().upload(os.path.join(self.dir, "none.mp4"), make_video(), self.profile)
        self.assertFalse(ok)
        self.assertIn("Không tìm thấy", self.profile[UPLOAD_ERROR_KEY])
        self.assertEqual(self.connects, 0)

    async def test_temporary_files_are_deleted_even_when_the_post_fails(self):
        temp = os.path.join(self.dir, "converted.mp4")

        class WithTemp(Demo):
            async def prepare(self, ctx):
                Path(temp).write_bytes(b"y")
                ctx.temp_files.append(temp)
                return temp

        async def boom(ctx, path):
            self.assertEqual(path, temp)
            raise RuntimeError("x")

        Demo.behaviour = staticmethod(boom)
        self.assertFalse(await WithTemp().upload(self.video_path, make_video(), self.profile))
        self.assertFalse(os.path.exists(temp))
        self.assertTrue(os.path.exists(self.video_path))  # the original is never deleted

    async def test_cancellation_is_not_swallowed_as_a_failure(self):
        async def hang(ctx, path):
            await asyncio.sleep(30)

        task = asyncio.create_task(self.run_demo(hang))
        await asyncio.sleep(0.3)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(self.session.pages[0].closed)

    async def test_two_uploads_in_parallel_do_not_share_state(self):
        async def slow(ctx, path):
            await asyncio.sleep(0.2)
            ctx.set_post_url(f"https://demo.test/{ctx.profile['id']}")
            return "ok"

        Demo.behaviour = staticmethod(slow)
        profiles = [{"id": "1"}, {"id": "2"}]
        results = await asyncio.gather(*[Demo().upload(self.video_path, make_video(), p) for p in profiles])
        self.assertEqual(results, [True, True])
        self.assertEqual([p[POST_URL_KEY] for p in profiles], ["https://demo.test/1", "https://demo.test/2"])


class CaptionTests(unittest.TestCase):
    def ctx(self, profile, platform_config=None):
        profile = dict(profile)
        if platform_config is not None:
            profile["demo"] = platform_config
        return UploadContext("demo", "Demo", "v.mp4", make_video(), profile, "1", "55", 5)

    def test_runtime_caption_beats_the_original_description(self):
        self.assertEqual(self.ctx({"_runtime_caption": "đã dịch"}).caption(), "đã dịch")

    def test_original_description_is_used_when_asked_or_when_there_is_no_caption(self):
        self.assertEqual(self.ctx({"_runtime_caption": "đã dịch"}, {"use_original_desc": True}).caption(), "mô tả gốc")
        self.assertEqual(self.ctx({}).caption(), "mô tả gốc")


class UploadWatchTests(unittest.TestCase):
    def test_alive_then_stalled_then_hard_cap(self):
        page = FakePage()
        watch = UploadWatch(page, hard_cap_seconds=100, stall_seconds=0.2)
        self.assertEqual(watch.reason(), "")
        import time

        time.sleep(0.3)
        self.assertEqual(watch.reason(), "stalled")
        watch.pulse()
        self.assertEqual(watch.reason(), "")
        capped = UploadWatch(page, hard_cap_seconds=0.0)
        self.assertEqual(capped.reason(), "hard_cap")

    def test_only_upload_looking_writes_count_as_activity(self):
        class Req:
            def __init__(self, method, url):
                self.method, self.url = method, url

        page = FakePage()
        watch = UploadWatch(page, hard_cap_seconds=100, stall_seconds=100)
        before = watch.last_activity
        watch._on_request(Req("GET", "https://x/upload/1"))
        watch._on_request(Req("POST", "https://x/api/like"))
        self.assertEqual(watch.last_activity, before)
        watch._on_request(Req("POST", "https://x/rupload/9"))
        self.assertGreater(watch.last_activity, before)

    def test_detach_removes_the_listener(self):
        page = FakePage()
        watch = UploadWatch(page, hard_cap_seconds=1)
        watch.detach()
        self.assertEqual(page.handlers["request"], [])

    def test_upload_budget_grows_with_size_within_bounds(self):
        self.assertAlmostEqual(upload_budget(1024), 300, delta=1)
        self.assertGreater(upload_budget(200 * 1024 * 1024), 300)
        self.assertEqual(upload_budget(10 * 1024**4), 1800)


if __name__ == "__main__":
    unittest.main()
