import asyncio
import threading
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from datetime import datetime

from application.publishing.upload_pipeline import UploadPipeline, _daily_cap_reached
from profile_automation.uploaders.base_uploader import UploadLimitReached, UploadSkipped, UploadUnconfirmed
from services.browser.profile_browser_lock import profile_browser_lock
from services.runtime.workload_coordinator import WorkloadCancelled


class _UnconfirmedUploader:
    def upload(self, _video_path, _video, _profile):
        raise UploadUnconfirmed("TikTok không xác nhận trong 45 giây.")


class _BarrierUploader:
    """Succeeds only if every platform is inside upload() at the same moment."""

    def __init__(self, barrier):
        self.barrier = barrier

    def upload(self, _video_path, _video, _profile):
        self.barrier.wait(timeout=5)
        return True


class _ResultUploader:
    def __init__(self, result=True, error=None):
        self.result = result
        self.error = error
        self.profile_ids = []

    def upload(self, _video_path, _video, profile):
        self.profile_ids.append(id(profile))
        if self.error is not None:
            raise self.error
        return self.result


class _UrlUploader:
    """Succeeds and leaves the post's URL in its profile copy, like the real uploaders."""

    def __init__(self, url):
        self.url = url

    def upload(self, _video_path, _video, profile):
        from profile_automation.uploaders.base_uploader import POST_URL_KEY

        profile[POST_URL_KEY] = self.url
        return True


class _WaitingUploader:
    """Like the real uploaders: it sits in the shared wait helper until the upload "reaches 100%" (never, here)."""

    def __init__(self):
        self.started = threading.Event()
        self.finished_normally = False

    def upload(self, _video_path, _video, _profile):
        from services.browser import shared_browser_pump

        self.started.set()
        for _ in range(600):  # up to 60 s
            shared_browser_pump.sleep(0.1)
        self.finished_normally = True
        return True


def _all_platforms_profile():
    return {
        "id": "3",
        "tiktok": {"enabled": True, "min_interval_minutes": 10},
        "facebook": {"enabled": True},
        "youtube": {"enabled": True},
    }


def _fast_pipeline(**uploaders):
    pipeline = UploadPipeline()
    for name, uploader in uploaders.items():
        setattr(pipeline, f"{name}_uploader", uploader)
    return pipeline


_PATCHES = (
    patch("application.publishing.upload_pipeline.workload_slot", side_effect=lambda *a, **k: nullcontext()),
    patch("application.publishing.upload_pipeline.remaining_cooldown", return_value=0),
    patch("application.publishing.upload_pipeline.record_upload"),
    patch("application.publishing.upload_pipeline.PLATFORM_START_STAGGER_SECONDS", 0),
    # Never read the real pause file: a real YouTube pause for profile 3 would skip the uploader.
    patch("application.publishing.upload_pipeline.pause_status", return_value=(0.0, "")),
    patch("application.publishing.upload_pipeline.pause_platform"),
    patch("application.publishing.upload_pipeline.rest_after_warning", return_value=1_800_000_000.0),
    patch("application.publishing.upload_pipeline.end_rest"),
)


class UploadPipelineTests(unittest.TestCase):
    def test_verification_holds_only_its_platform_before_the_uploader_runs(self):
        from core.account_alerts import report_account_issue

        held = _ResultUploader()
        allowed = _ResultUploader()
        pipe = _fast_pipeline(tiktok=held, facebook=allowed)
        report_account_issue("held-test", "tiktok", "comments", "Đang có CAPTCHA.")
        results = pipe.run("video.mp4", SimpleNamespace(aweme_id="wait-42"), {
            "id": "held-test", "tiktok": {"enabled": True}, "facebook": {"enabled": True},
        })
        self.assertEqual(results, {"tiktok": "waiting_verification", "facebook": True})
        self.assertFalse(held.profile_ids)
        self.assertEqual(len(allowed.profile_ids), 1)

    @patch("application.publishing.upload_pipeline.workload_slot", return_value=nullcontext())
    def test_unconfirmed_publish_is_reported_as_failure(self, _workload_slot):
        pipeline = UploadPipeline()
        pipeline.tiktok_uploader = _UnconfirmedUploader()
        statuses = []

        results = pipeline.run(
            "video.mp4",
            SimpleNamespace(aweme_id="video-1"),
            {
                # Not a real profile id: this test must never read a real TikTok cooldown.
                "id": "unconfirmed-test",
                "tiktok": {"enabled": True},
                "facebook": {"enabled": False},
                "youtube": {"enabled": False},
            },
            on_platform_status=lambda *args: statuses.append(args),
        )

        self.assertEqual(results, {"tiktok": False})
        self.assertEqual(statuses[-1][0:2], ("tiktok", "failed"))
        self.assertIn("không xác nhận", statuses[-1][2])


    def setUp(self):
        for patcher in _PATCHES:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_job_cancelled_in_the_middle_of_an_upload_stops_it(self):
        uploader = _WaitingUploader()
        pipeline = _fast_pipeline(facebook=uploader)
        cancelled = threading.Event()
        statuses = []
        profile = {"id": "5", "tiktok": {"enabled": False}, "facebook": {"enabled": True}, "youtube": {"enabled": False}}
        outcome = {}

        def run():
            try:
                pipeline.run(
                    "video.mp4",
                    SimpleNamespace(aweme_id="v1"),
                    profile,
                    on_platform_status=lambda *args, **kwargs: statuses.append(args),
                    should_cancel=cancelled.is_set,
                )
            except WorkloadCancelled as exc:
                outcome["cancelled"] = exc

        worker = threading.Thread(target=run)
        worker.start()
        self.assertTrue(uploader.started.wait(5))
        cancelled.set()
        worker.join(10)

        self.assertFalse(worker.is_alive(), "the upload kept running after the job was cancelled")
        self.assertIn("cancelled", outcome)
        self.assertFalse(uploader.finished_normally)

    def test_the_post_url_is_reported_with_the_success(self):
        pipeline = _fast_pipeline(youtube=_UrlUploader("https://youtube.com/shorts/abcdefghijk"))
        calls = []
        profile = {"id": "3", "tiktok": {"enabled": False}, "facebook": {"enabled": False}, "youtube": {"enabled": True}}

        pipeline.run(
            "video.mp4",
            SimpleNamespace(aweme_id="v1"),
            profile,
            on_platform_status=lambda *args, **kwargs: calls.append((args, kwargs)),
        )

        success = [c for c in calls if c[0][1] == "success"]
        self.assertEqual(len(success), 1)
        self.assertEqual(success[0][1], {"post_url": "https://youtube.com/shorts/abcdefghijk"})

    def test_a_confirmed_post_queues_the_first_comment(self):
        from unittest import mock
        from application.engagement import first_comment

        sink = mock.Mock(return_value={"id": "t"})
        first_comment.set_first_comment_sink(sink)
        self.addCleanup(first_comment.set_first_comment_sink, None)
        settings = {"enabled": True, "texts": ["Link: https://s.shopee.vn/a"], "delay_minutes": 1}
        profile = {
            "id": "3",
            "tiktok": {"enabled": False},
            "facebook": {"enabled": False},
            "youtube": {"enabled": True},
            "first_comment": settings,
        }
        _fast_pipeline(youtube=_UrlUploader("https://youtube.com/shorts/abcdefghijk")).run(
            "video.mp4", SimpleNamespace(aweme_id="v1"), profile
        )
        sink.assert_called_once()
        self.assertEqual(sink.call_args.kwargs["post_url"], "https://youtube.com/shorts/abcdefghijk")
        self.assertEqual(sink.call_args.kwargs["delay_seconds"], 60)

        sink.reset_mock()
        _fast_pipeline(youtube=_ResultUploader(False)).run("video.mp4", SimpleNamespace(aweme_id="v2"), dict(profile))
        sink.assert_not_called()

    def test_a_platform_without_a_url_reports_success_the_old_way(self):
        pipeline = _fast_pipeline(youtube=_ResultUploader(True))
        calls = []
        profile = {"id": "3", "tiktok": {"enabled": False}, "facebook": {"enabled": False}, "youtube": {"enabled": True}}

        pipeline.run(
            "video.mp4",
            SimpleNamespace(aweme_id="v1"),
            profile,
            on_platform_status=lambda *args, **kwargs: calls.append((args, kwargs)),
        )

        success = [c for c in calls if c[0][1] == "success"]
        self.assertEqual(success[0][1], {})

    def test_platforms_publish_concurrently(self):
        barrier = threading.Barrier(3)
        pipeline = _fast_pipeline(
            tiktok=_BarrierUploader(barrier),
            facebook=_BarrierUploader(barrier),
            youtube=_BarrierUploader(barrier),
        )

        results = pipeline.run(
            "video.mp4", SimpleNamespace(aweme_id="v1"), _all_platforms_profile()
        )

        # A sequential pipeline would time out on the barrier and report failures.
        self.assertEqual(results, {"tiktok": True, "facebook": True, "youtube": True})

    def test_one_platform_failing_does_not_affect_the_others(self):
        pipeline = _fast_pipeline(
            tiktok=_ResultUploader(error=RuntimeError("boom")),
            facebook=_ResultUploader(True),
            youtube=_ResultUploader(error=UploadSkipped("bản quyền")),
        )
        statuses = []

        results = pipeline.run(
            "video.mp4",
            SimpleNamespace(aweme_id="v1"),
            _all_platforms_profile(),
            on_platform_status=lambda *args: statuses.append(args),
        )

        self.assertEqual(results, {"tiktok": False, "facebook": True, "youtube": "skipped"})
        final = {platform: status for platform, status, _ in statuses}
        self.assertEqual(final, {"tiktok": "failed", "facebook": "success", "youtube": "skipped"})

    def test_daily_limit_pauses_that_platform_and_skips_it_next_time(self):
        pauses = {}
        youtube = _ResultUploader(error=UploadLimitReached("YouTube đạt giới hạn hằng ngày."))
        pipeline = _fast_pipeline(
            tiktok=_ResultUploader(True), facebook=_ResultUploader(True), youtube=youtube
        )
        statuses = []

        def fake_status(profile_id, platform):
            return (3600.0, "đã dừng") if (profile_id, platform) in pauses else (0.0, "")

        def fake_pause(profile_id, platform, seconds=0, reason="", now=None):
            pauses[(profile_id, platform)] = reason

        with (
            patch("application.publishing.upload_pipeline.pause_status", side_effect=fake_status),
            patch("application.publishing.upload_pipeline.pause_platform", side_effect=fake_pause),
        ):
            first = pipeline.run(
                "video.mp4",
                SimpleNamespace(aweme_id="v1"),
                _all_platforms_profile(),
                on_platform_status=lambda *args: statuses.append(args),
            )
            second = pipeline.run(
                "video.mp4", SimpleNamespace(aweme_id="v2"), _all_platforms_profile()
            )

        self.assertEqual(first, {"tiktok": True, "facebook": True, "youtube": False})
        self.assertEqual(pauses, {("3", "youtube"): "YouTube đạt giới hạn hằng ngày."})
        self.assertEqual(
            [s for s in statuses if s[0] == "youtube"][-1][1], "failed"
        )
        # While paused the platform fails fast without opening the browser again.
        self.assertEqual(second["youtube"], False)
        self.assertEqual(len(youtube.profile_ids), 1)

    def test_youtube_waits_for_its_own_gap_and_records_the_upload(self):
        youtube = _ResultUploader(True)
        pipeline = _fast_pipeline(tiktok=_ResultUploader(True), facebook=_ResultUploader(True), youtube=youtube)
        profile = _all_platforms_profile()
        profile["youtube"]["min_interval_minutes"] = 30
        waits, records = [], []

        def wait(platform, account, seconds, **kwargs):
            lock = profile_browser_lock("3")
            free = lock.acquire(blocking=False)
            if free:
                lock.release()
            waits.append((platform, seconds, free))

        with (
            patch(
                "application.publishing.upload_pipeline.remaining_cooldown",
                side_effect=lambda platform, account, seconds: 120.0 if platform == "youtube" and not waits else 0.0,
            ),
            patch("application.publishing.upload_pipeline.wait_for_cooldown", side_effect=wait),
            patch(
                "application.publishing.upload_pipeline.record_upload",
                side_effect=lambda platform, account: records.append(platform),
            ),
        ):
            results = pipeline.run("video.mp4", SimpleNamespace(aweme_id="v1"), profile)

        self.assertEqual(results, {"tiktok": True, "facebook": True, "youtube": True})
        self.assertEqual([platform for platform, *_ in waits], ["youtube"])
        self.assertTrue(waits[0][2])  # the profile's browser stays free for everything else meanwhile
        # The configured 30 minutes is a floor: the wait only ever gets a small random extra on top.
        self.assertTrue(1800.0 <= waits[0][1] <= 1800.0 * 1.25)
        # TikTok records its own upload; the pipeline records the others.
        self.assertEqual(sorted(records), ["facebook", "youtube"])

    def test_a_check_asked_for_while_posting_rests_the_account_and_an_ordinary_error_does_not(self):
        pipeline = _fast_pipeline(
            tiktok=_ResultUploader(error=RuntimeError("TikTok đang hiện CAPTCHA.")),
            facebook=_ResultUploader(error=RuntimeError("Mất mạng.")),
            youtube=_ResultUploader(True),
        )
        statuses = []
        with (
            patch("application.publishing.upload_pipeline.rest_after_warning", return_value=1_800_000_000.0) as rest,
            patch("application.publishing.upload_pipeline.end_rest") as end,
        ):
            pipeline.run("video.mp4", SimpleNamespace(aweme_id="v1"), _all_platforms_profile(),
                         on_platform_status=lambda *args: statuses.append(args))
        self.assertEqual([call.args[:2] for call in rest.call_args_list], [("3", "tiktok")])
        self.assertEqual([call.args[:2] for call in end.call_args_list], [("3", "youtube")])
        message = next(s[2] for s in statuses if s[:2] == ("tiktok", "failed"))
        self.assertIn("nghỉ đến", message)

    def test_daily_cap_counts_todays_posts_and_pauses_until_midnight(self):
        store = SimpleNamespace(count_platform_successes=lambda profile_id, platform, since: 3)
        now = datetime(2026, 10, 14, 20, 0, 0)
        profile = {"id": "3", "youtube": {"daily_limit": 3}, "tiktok": {"daily_limit": 0}}

        capped = _daily_cap_reached(profile, "youtube", now=now, store=store)

        self.assertIsNotNone(capped)
        self.assertIn("3/3", str(capped))
        # 4 hours until midnight, plus a minute of margin.
        self.assertEqual(capped.resume_after_seconds, 4 * 3600 + 60)
        self.assertIsNone(_daily_cap_reached(profile, "tiktok", now=now, store=store))
        self.assertIsNone(
            _daily_cap_reached(profile, "youtube", now=now, store=SimpleNamespace(count_platform_successes=lambda *a: 2))
        )

    def test_a_platform_over_its_daily_cap_is_not_published_to(self):
        youtube = _ResultUploader(True)
        pipeline = _fast_pipeline(tiktok=_ResultUploader(True), facebook=_ResultUploader(True), youtube=youtube)
        pauses = []
        capped = _daily_cap_reached(
            {"id": "3", "youtube": {"daily_limit": 1}},
            "youtube",
            store=SimpleNamespace(count_platform_successes=lambda *a: 1),
        )

        def fake_cap(profile, platform, **_kwargs):
            return capped if platform == "youtube" else None

        with (
            patch("application.publishing.upload_pipeline._daily_cap_reached", side_effect=fake_cap),
            patch(
                "application.publishing.upload_pipeline.pause_platform",
                side_effect=lambda *a, **k: pauses.append(k),
            ),
        ):
            results = pipeline.run("video.mp4", SimpleNamespace(aweme_id="v1"), _all_platforms_profile())

        self.assertEqual(results, {"tiktok": True, "facebook": True, "youtube": False})
        self.assertEqual(youtube.profile_ids, [])
        self.assertEqual(pauses[0]["seconds"], capped.resume_after_seconds)

    def test_already_successful_platforms_are_not_published_again(self):
        facebook = _ResultUploader(True)
        pipeline = _fast_pipeline(
            tiktok=_ResultUploader(error=AssertionError("must not run")),
            facebook=facebook,
            youtube=_ResultUploader(True),
        )

        results = pipeline.run(
            "video.mp4",
            SimpleNamespace(aweme_id="v1"),
            _all_platforms_profile(),
            successful_platforms={"tiktok"},
        )

        self.assertEqual(results, {"tiktok": True, "facebook": True, "youtube": True})
        self.assertEqual(len(facebook.profile_ids), 1)

    def test_each_platform_gets_its_own_profile_copy(self):
        tiktok, facebook = _ResultUploader(True), _ResultUploader(True)
        pipeline = _fast_pipeline(tiktok=tiktok, facebook=facebook, youtube=_ResultUploader(True))
        profile = _all_platforms_profile()

        pipeline.run("video.mp4", SimpleNamespace(aweme_id="v1"), profile)

        self.assertNotEqual(tiktok.profile_ids[0], facebook.profile_ids[0])
        self.assertNotIn(id(profile), tiktok.profile_ids + facebook.profile_ids)

    def test_cancellation_is_raised_after_all_platforms_settle(self):
        pipeline = _fast_pipeline(
            tiktok=_ResultUploader(error=WorkloadCancelled("hủy")),
            facebook=_ResultUploader(True),
            youtube=_ResultUploader(True),
        )
        statuses = []

        with self.assertRaises(WorkloadCancelled):
            pipeline.run(
                "video.mp4",
                SimpleNamespace(aweme_id="v1"),
                _all_platforms_profile(),
                on_platform_status=lambda *args: statuses.append(args),
            )

        self.assertIn(("tiktok", "pending", ""), statuses)


    def test_one_banner_and_one_summary_are_logged_for_the_whole_video(self):
        pipeline = _fast_pipeline(
            tiktok=_ResultUploader(True),
            facebook=_ResultUploader(error=RuntimeError("boom")),
            youtube=_ResultUploader(error=UploadSkipped("bản quyền")),
        )

        with patch("application.publishing.upload_pipeline.log_video_banner") as banner, patch(
            "application.publishing.upload_pipeline.log_video_summary"
        ) as summary:
            pipeline.run("video.mp4", SimpleNamespace(aweme_id="v1"), _all_platforms_profile())

        banner.assert_called_once_with("3", "v1", ["TikTok", "Facebook", "YouTube"])
        summary.assert_called_once()
        _profile_id, _video_id, total, outcomes = summary.call_args.args
        self.assertGreaterEqual(total, 0)
        self.assertEqual(
            [(name, status, reason) for name, status, _seconds, reason in outcomes],
            [
                ("TikTok", "thành công", ""),
                ("Facebook", "thất bại", "boom"),
                ("YouTube", "bỏ qua", "bản quyền"),
            ],
        )
        self.assertEqual(summary.call_args.kwargs["level"], "warning")


if __name__ == "__main__":
    unittest.main()


class CallUploaderTests(unittest.TestCase):
    """The pipeline's worker threads run async uploaders on their own event loop."""

    def test_an_async_uploader_runs_from_a_plain_thread_and_a_sync_one_still_works(self):
        import threading

        from application.publishing.upload_pipeline import _call_uploader

        class AsyncOne:
            async def upload(self, path, video, profile):
                await asyncio.sleep(0.05)
                return path == "a.mp4"

        class SyncOne:
            def upload(self, path, video, profile):
                return True

        results = {}

        def work(name, uploader):
            results[name] = _call_uploader(uploader, "a.mp4", None, {})

        threads = [threading.Thread(target=work, args=(n, u)) for n, u in (("a", AsyncOne()), ("b", AsyncOne()), ("s", SyncOne()))]
        [t.start() for t in threads]
        [t.join(10) for t in threads]
        self.assertEqual(results, {"a": True, "b": True, "s": True})

    def test_enabled_platforms_include_x_and_instagram(self):
        from application.publishing.upload_pipeline import enabled_platform_names

        profile = {"tiktok": {"enabled": False}, "x": {"enabled": True}, "instagram": {"enabled": True}}
        self.assertEqual(enabled_platform_names(profile, "douyin"), ["x", "instagram"])
        self.assertEqual(enabled_platform_names(profile, "x"), ["instagram"])  # never repost to the source platform


class _AsyncUploaderStub:
    """An async uploader: it can only finish when every platform is inside upload() on the same loop."""

    def __init__(self, gate, result=True, error=None, hold=0.0):
        self.gate = gate
        self.result = result
        self.error = error
        self.hold = hold
        self.loops = []
        self.hubs = []

    async def upload(self, _video_path, _video, profile):
        from services.browser import async_browser

        self.loops.append(id(asyncio.get_running_loop()))
        self.hubs.append(async_browser.current_hub())
        self.gate["inside"] += 1
        for _ in range(100):
            if self.gate["inside"] >= self.gate["need"]:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(self.hold)
        if self.error is not None:
            raise self.error
        return self.result


class AsyncPublishingTests(unittest.TestCase):
    def setUp(self):
        for patcher in _PATCHES:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_every_platform_runs_on_one_loop_and_shares_one_browser_hub(self):
        gate = {"inside": 0, "need": 3}
        stubs = {name: _AsyncUploaderStub(gate) for name in ("tiktok", "facebook", "youtube")}
        pipeline = _fast_pipeline(**stubs)

        results = pipeline.run("video.mp4", SimpleNamespace(aweme_id="v1"), _all_platforms_profile())

        self.assertEqual(results, {"tiktok": True, "facebook": True, "youtube": True})
        self.assertEqual(len({loop for stub in stubs.values() for loop in stub.loops}), 1)
        hubs = {id(hub) for stub in stubs.values() for hub in stub.hubs}
        self.assertEqual(len(hubs), 1)
        self.assertNotIn(id(None), hubs)

    def test_a_mix_of_async_and_sync_uploaders_in_one_run(self):
        gate = {"inside": 0, "need": 1}
        pipeline = _fast_pipeline(
            tiktok=_AsyncUploaderStub(gate), facebook=_ResultUploader(True), youtube=_ResultUploader(False)
        )
        results = pipeline.run("video.mp4", SimpleNamespace(aweme_id="v1"), _all_platforms_profile())
        self.assertEqual(results, {"tiktok": True, "facebook": True, "youtube": False})

    def test_an_async_uploader_raising_the_pipeline_exceptions_is_mapped_like_a_sync_one(self):
        gate = {"inside": 0, "need": 3}
        pipeline = _fast_pipeline(
            tiktok=_AsyncUploaderStub(gate, error=UploadUnconfirmed("chưa xác nhận")),
            facebook=_AsyncUploaderStub(gate, error=UploadSkipped("bản quyền")),
            youtube=_AsyncUploaderStub(gate, error=RuntimeError("boom")),
        )
        statuses = []
        results = pipeline.run(
            "video.mp4", SimpleNamespace(aweme_id="v1"), _all_platforms_profile(),
            on_platform_status=lambda *args, **kwargs: statuses.append(args[:2]),
        )
        self.assertEqual(results, {"tiktok": False, "facebook": "skipped", "youtube": False})
        self.assertIn(("tiktok", "failed"), statuses)
        self.assertIn(("facebook", "skipped"), statuses)

    def test_a_slow_platform_does_not_hold_back_the_others(self):
        import time as _time

        gate = {"inside": 0, "need": 3}
        pipeline = _fast_pipeline(
            tiktok=_AsyncUploaderStub(gate, hold=1.0),
            facebook=_AsyncUploaderStub(gate, hold=1.0),
            youtube=_AsyncUploaderStub(gate, hold=1.0),
        )
        started = _time.monotonic()
        pipeline.run("video.mp4", SimpleNamespace(aweme_id="v1"), _all_platforms_profile())
        self.assertLess(_time.monotonic() - started, 2.5)  # three one-second uploads overlap instead of adding up

    def test_a_stopped_job_ends_an_async_upload_at_its_next_wait_and_raises_cancelled(self):
        from services.browser import async_wait

        class Waiting:
            started = threading.Event()

            async def upload(self, *_a):
                self.started.set()
                for _ in range(600):
                    await async_wait.sleep(0.1)
                return True

        waiting = Waiting()
        pipeline = _fast_pipeline(tiktok=waiting, facebook=_ResultUploader(True), youtube=_ResultUploader(True))
        cancelled = threading.Event()
        threading.Timer(0.5, cancelled.set).start()
        with self.assertRaises(WorkloadCancelled):
            pipeline.run(
                "video.mp4", SimpleNamespace(aweme_id="v1"), _all_platforms_profile(), should_cancel=cancelled.is_set
            )
        self.assertTrue(waiting.started.is_set())

    def test_the_workload_slot_is_given_back_after_every_platform(self):
        from contextlib import contextmanager

        held = {"now": 0, "max": 0}

        @contextmanager
        def slot(*_a, **_k):
            held["now"] += 1
            held["max"] = max(held["max"], held["now"])
            try:
                yield {}
            finally:
                held["now"] -= 1

        gate = {"inside": 0, "need": 3}
        pipeline = _fast_pipeline(
            tiktok=_AsyncUploaderStub(gate), facebook=_AsyncUploaderStub(gate), youtube=_AsyncUploaderStub(gate, error=RuntimeError("x"))
        )
        with patch("application.publishing.upload_pipeline.workload_slot", slot):
            pipeline.run("video.mp4", SimpleNamespace(aweme_id="v1"), _all_platforms_profile())
        self.assertEqual(held["now"], 0)
        self.assertEqual(held["max"], 3)

    def test_run_works_from_a_thread_that_already_has_an_event_loop(self):
        async def inside():
            pipeline = _fast_pipeline(
                tiktok=_ResultUploader(True), facebook=_ResultUploader(True), youtube=_ResultUploader(True)
            )
            return pipeline.run("video.mp4", SimpleNamespace(aweme_id="v1"), _all_platforms_profile())

        self.assertEqual(asyncio.run(inside()), {"tiktok": True, "facebook": True, "youtube": True})

    def test_x_and_instagram_are_published_when_enabled(self):
        gate = {"inside": 0, "need": 2}
        pipeline = _fast_pipeline(tiktok=_ResultUploader(True))
        pipeline.x_uploader = _AsyncUploaderStub(gate)
        pipeline.instagram_uploader = _AsyncUploaderStub(gate)
        profile = {"id": "3", "tiktok": {"enabled": False}, "x": {"enabled": True}, "instagram": {"enabled": True}}
        results = pipeline.run("video.mp4", SimpleNamespace(aweme_id="v1"), profile)
        self.assertEqual(results, {"x": True, "instagram": True})
