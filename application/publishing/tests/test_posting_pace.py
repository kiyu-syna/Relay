import random
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from application.publishing.extension_upload_service import ExtensionUploadService
from application.publishing.manual_publish_service import (
    ManualPublishItem,
    ManualPublishRequest,
    ManualPublishService,
    ManualPublishTarget,
)
from application.publishing.posting_pace import HOLD_PREFIX, PostingPace
from application.tracking.profile_management_service import ProfileManagementService
from application.workflows.video_job_store import VideoJobStore
from profile_automation.uploaders import platform_pause, upload_cooldown

NOON = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0).timestamp()
HOUR = 3600


class PaceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for module in (platform_pause, upload_cooldown):  # never the real state files
            patcher = patch.object(module, "profile_state_dir", return_value=self.root / "state")
            patcher.start()
            self.addCleanup(patcher.stop)
        self.now = NOON
        self.jobs = VideoJobStore(str(self.root / "jobs.json"))
        self.pace = PostingPace(self.jobs, clock=lambda: self.now, rng=random.Random(1))
        self.profiles = ProfileManagementService(self.root / "profiles", self.root / "profile-state")
        profile = self.profiles.create("2", "Creator")
        for platform in ("x", "facebook"):
            profile[platform]["enabled"] = True
        self.profile = self.profiles.save("2", profile)

    def job(self, video_id="v", names=("x",), **extra):
        return {"profile_id": "2", "video_id": video_id, "enabled_platforms": list(names), "platforms": {}, "scheduled_at": "", **extra}

    def test_the_first_post_goes_out_and_the_second_waits_an_hour(self):
        self.assertIsNone(self.pace.claim(self.profile, self.job("a")))
        hold = self.pace.claim(self.profile, self.job("b"))
        self.assertGreaterEqual(hold.until, NOON + HOUR)
        self.assertLessEqual(hold.until, NOON + HOUR * 1.25)
        self.assertTrue(hold.reason.startswith(HOLD_PREFIX))
        self.assertIn("60 phút", hold.reason)

    def test_a_failed_upload_gives_its_turn_back(self):
        self.pace.claim(self.profile, self.job("a"))
        self.pace.release("2", "a")
        self.assertIsNone(self.pace.claim(self.profile, self.job("b")))

    def test_another_account_and_another_platform_do_not_wait(self):
        self.pace.claim(self.profile, self.job("a"))
        self.assertIsNone(self.pace.claim(self.profile, self.job("b", ("facebook",))))
        self.assertIsNone(self.pace.claim(self.profile, {**self.job("c"), "profile_id": "9"}))

    def test_a_full_day_moves_the_video_to_the_next_mornings_hour(self):
        today = datetime.fromtimestamp(NOON).date().isoformat()
        with patch.object(self.jobs, "count_platform_successes", side_effect=lambda p, k, since: 5 if since.startswith(today) else 0):
            hold = self.pace.claim(self.profile, self.job("a"))
        when = datetime.fromtimestamp(hold.until)
        self.assertEqual((when.date(), when.hour), (datetime.fromtimestamp(NOON).date() + timedelta(days=1), 17))
        self.assertIn("đủ 5 bài", hold.reason)

    def test_no_limits_means_no_waiting(self):
        self.profile["x"].update(min_interval_minutes=0, daily_limit=0)
        self.pace.claim(self.profile, self.job("a"))
        self.assertIsNone(self.pace.claim(self.profile, self.job("b")))

    def test_a_resting_platform_holds_the_video_only_when_no_other_can_post(self):
        until = platform_pause.rest_after_warning("2", "x", "X hiện CAPTCHA.", now=NOON)
        hold = self.pace.claim(self.profile, self.job("a"))
        self.assertEqual(hold.until, until)
        self.assertIn("CAPTCHA", hold.reason)
        self.assertIsNone(self.pace.claim(self.profile, self.job("b", ("x", "facebook"))))

    def test_posts_that_already_went_out_are_not_waited_for(self):
        self.pace.claim(self.profile, self.job("a"))
        done = self.job("b", ("x", "facebook"), platforms={"x": {"status": "success"}})
        self.assertIsNone(self.pace.claim(self.profile, done))

    def test_rests_grow_until_a_post_goes_through(self):
        steps = []
        now = NOON
        for _ in range(5):
            until = platform_pause.rest_after_warning("2", "x", "CAPTCHA", now=now)
            self.assertEqual(platform_pause.rest_after_warning("2", "x", "CAPTCHA", now=now + 1), until)  # one warning, seen twice
            steps.append(int(until - now))
            now = until + 60
        self.assertEqual(steps, [1800, 7200, 21600, 86400, 86400])
        platform_pause.end_rest("2", "x", forget=True)
        self.assertEqual(platform_pause.rest_after_warning("2", "x", "CAPTCHA", now=now) - now, 1800)
        self.assertEqual(platform_pause.rest_after_warning("2", "facebook", "khóa", kind="restricted", now=now) - now, 21600)

    def test_a_good_sign_in_check_ends_a_rest_but_not_a_posting_limit(self):
        now = datetime.now().timestamp()
        self.pace.note_check("2", "x", False, "X hiện CAPTCHA.")
        platform_pause.pause_platform("2", "facebook", 3600, "đủ bài", now=now)
        self.assertEqual(self.pace.awake("2", ("x", "facebook")), ("facebook",))
        self.pace.note_check("2", "x", True, "")
        self.pace.note_check("2", "facebook", True, "")
        self.assertEqual(self.pace.awake("2", ("x",)), ("x",))
        self.assertGreater(platform_pause.pause_status("2", "facebook")[0], 0)
        self.pace.note_check("2", "x", False, "Chưa đăng nhập.")
        self.assertEqual(self.pace.awake("2", ("x",)), ("x",))

    def _services(self):
        ingest = ExtensionUploadService(self.jobs, self.profiles, self.pace)
        ready = Mock()
        ready.ensure_ready.return_value = {"ready": True}
        return ingest, ManualPublishService(ingest, ready), ready

    def _submit(self, service, *names, scheduled=""):
        for name in names:
            (self.root / name).write_bytes(name.encode())
        items = tuple(ManualPublishItem(str(self.root / name), "Mô tả", scheduled) for name in names)
        with patch("application.publishing.extension_upload_service.get_tracking_download_path",
                   side_effect=lambda profile, video, *_: str(self.root / f"managed-{video}.mp4")):
            service.submit(ManualPublishRequest(items=items, targets=(ManualPublishTarget("2", ("x",)),)))

    def test_ten_videos_at_once_become_one_post_and_a_spaced_schedule(self):
        ingest, service, _ready = self._services()
        with patch.object(ingest, "_process_managed_upload"):
            self._submit(service, *(f"{n}.mp4" for n in range(10)))
        rows = self.jobs.list_jobs(include_terminal=True)
        waiting = sorted(datetime.fromisoformat(j["scheduled_at"].replace("Z", "+00:00")).timestamp() for j in rows if j["status"] == "scheduled")
        self.assertEqual(len(waiting), 9)
        self.assertTrue(all(b - a >= HOUR - 1 for a, b in zip([NOON, *waiting], waiting)))
        days = {}
        for t in waiting:
            days[datetime.fromtimestamp(t).date()] = days.get(datetime.fromtimestamp(t).date(), 0) + 1
        self.assertEqual(max(days.values()), 5)
        self.assertEqual(days[datetime.fromtimestamp(NOON).date()], 4)
        self.assertTrue(all(j["last_error"].startswith(HOLD_PREFIX) for j in rows if j["status"] == "scheduled"))

    def test_a_due_video_of_a_resting_account_is_moved_without_opening_the_browser(self):
        ingest, service, ready = self._services()
        self._submit(service, "a.mp4", scheduled=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat())
        job = self.jobs.list_jobs(include_terminal=True)[0]
        self.now = datetime.fromisoformat(job["scheduled_at"].replace("Z", "+00:00")).timestamp()
        until = platform_pause.rest_after_warning("2", "x", "CAPTCHA", now=self.now)
        ready.ensure_ready.reset_mock()
        self.assertEqual(service.run_due_jobs(now=datetime.fromtimestamp(self.now, timezone.utc)), 0)
        ready.ensure_ready.assert_not_called()
        moved = self.jobs.get_job("2", job["video_id"])
        self.assertEqual(moved["status"], "scheduled")
        self.assertAlmostEqual(datetime.fromisoformat(moved["scheduled_at"].replace("Z", "+00:00")).timestamp(), until, delta=1)


if __name__ == "__main__":
    unittest.main()
