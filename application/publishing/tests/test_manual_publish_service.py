import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from application.workflows.video_job_store import VideoJobStore
from application.publishing.extension_upload_service import LOCAL_SOURCE_KEY, ExtensionUploadService
from application.publishing.manual_publish_service import (
    ManualPublishItem,
    ManualPublishRequest,
    ManualPublishService,
    ManualPublishTarget,
)
from application.tracking.profile_management_service import ProfileManagementService


class ManualPublishServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.temp.name)
        self.profiles = ProfileManagementService(self.root / "profiles", self.root / "state")
        profile = self.profiles.create("2", "Creator")
        profile["tiktok"]["enabled"] = True
        profile["youtube"]["enabled"] = True
        self.profiles.save("2", profile)
        self.ingest = ExtensionUploadService(
            VideoJobStore(str(self.root / "jobs.json")),
            self.profiles,
        )
        self.ready_check = Mock()
        self.ready_check.profile_states.return_value = {}
        self.ready_check.ensure_ready.return_value = {
            "ready": True,
            "message": "Sẵn sàng đăng.",
            "checks": [],
        }
        self.service = ManualPublishService(self.ingest, self.ready_check)
        self.video_a = self.root / "a.mp4"
        self.video_b = self.root / "b.mov"
        self.video_a.write_bytes(b"video-a")
        self.video_b.write_bytes(b"video-b")

    def tearDown(self):
        self.temp.cleanup()

    def test_submit_creates_one_job_per_file_and_profile(self):
        request = ManualPublishRequest(
            file_paths=(str(self.video_a), str(self.video_b)),
            caption="Caption local",
            batch_name="Lô game tháng 7",
            targets=(ManualPublishTarget("2", ("tiktok", "youtube")),),
        )
        with patch.object(
            self.ingest,
            "submit",
            side_effect=lambda item: {
                "accepted": True,
                "job": {"profile_id": item.profile_id, "video_id": item.video_id},
            },
        ) as submit:
            result = self.service.submit(request)

        self.assertEqual(result["file_count"], 2)
        self.assertEqual(result["job_count"], 2)
        first, second = [call.args[0] for call in submit.call_args_list]
        self.assertNotEqual(first.video_id, second.video_id)
        self.assertEqual(first.description, "Caption local")
        self.assertEqual(first.platforms, ("tiktok", "youtube"))
        self.assertEqual(first.source_key, LOCAL_SOURCE_KEY)
        self.assertTrue(first.use_supplied_caption)
        self.assertEqual(first.batch_id, result["batch_id"])
        self.assertEqual(first.batch_name, "Lô game tháng 7")
        self.assertEqual(second.batch_name, "Lô game tháng 7")
        self.assertEqual(result["batch_name"], "Lô game tháng 7")

    def test_youtube_video_type_is_sent_with_the_job(self):
        request = ManualPublishRequest(
            items=(ManualPublishItem(file_path=str(self.video_a), caption="Caption"),),
            targets=(ManualPublishTarget("2", ("youtube",), "regular"),),
        )
        with patch.object(self.ingest, "submit", return_value={"accepted": True, "job": {}}) as submit:
            self.service.submit(request)
        self.assertEqual(submit.call_args.args[0].youtube_video_type, "regular")

    def test_cover_is_validated_and_passed_to_every_job(self):
        cover = self.root / "cover.png"
        from PIL import Image

        Image.new("RGB", (4, 4), "blue").save(cover, "PNG")
        item = ManualPublishItem(file_path=str(self.video_a), caption="Caption", cover_path=str(cover))
        request = ManualPublishRequest(items=(item,), targets=(ManualPublishTarget("2", ("tiktok", "youtube")),))
        with patch.object(self.ingest, "submit", side_effect=lambda r: {"accepted": True, "job": {}}) as submit:
            self.service.submit(request)
        self.assertEqual(submit.call_args.args[0].cover_path, str(cover.resolve()))

    def test_bad_cover_is_rejected(self):
        for name, data in (("cover.gif", b"x"), ("missing.png", None), ("fake.png", b"not an image"), ("empty.jpg", b"")):
            path = self.root / name
            if data is not None:
                path.write_bytes(data)
            item = ManualPublishItem(file_path=str(self.video_a), caption="Caption", cover_path=str(path))
            request = ManualPublishRequest(items=(item,), targets=(ManualPublishTarget("2", ("tiktok",)),))
            with self.assertRaises(ValueError):
                self.service.submit(request)

    def test_periodic_login_check_skips_profiles_that_are_publishing(self):
        with patch.object(self.ingest.jobs, "list_jobs", return_value=[]):
            self.ready_check.start_checks.reset_mock()
            queued = self.service.run_periodic_login_check()
        self.assertEqual(queued, 1)
        targets = list(self.ready_check.start_checks.call_args.args[0])
        self.assertEqual(targets[0][0], "2")
        self.assertEqual(set(targets[0][1]), {"tiktok", "youtube"})
        self.assertFalse(self.ready_check.start_checks.call_args.kwargs["force"])

        busy = [{"profile_id": "2", "active": True}]
        with patch.object(self.ingest.jobs, "list_jobs", return_value=busy):
            self.ready_check.start_checks.reset_mock()
            self.assertEqual(self.service.run_periodic_login_check(), 0)
        self.ready_check.start_checks.assert_not_called()

    def test_periodic_login_check_survives_a_failing_check(self):
        self.ready_check.start_checks.side_effect = RuntimeError("browser gone")
        with patch.object(self.ingest.jobs, "list_jobs", return_value=[]):
            self.assertEqual(self.service.run_periodic_login_check(), 0)

    def test_periodic_login_interval_uses_saved_settings(self):
        from application.publishing.manual_publish_service import login_check_interval_seconds
        with patch("application.publishing.manual_publish_service.app_config.settings", {"LOGIN_CHECK_ENABLED": False, "LOGIN_CHECK_INTERVAL_MINUTES": 15}):
            self.assertEqual(login_check_interval_seconds(), 0)
        with patch("application.publishing.manual_publish_service.app_config.settings", {"LOGIN_CHECK_ENABLED": True, "LOGIN_CHECK_INTERVAL_MINUTES": 120}):
            self.assertEqual(login_check_interval_seconds(), 7200)

    def test_scheduler_applies_live_disable_and_reenable_without_stopping_jobs(self):
        self.service._scheduler_stop = Mock()
        self.service._scheduler_stop.wait.side_effect = [False, False, False, True]
        with patch.object(self.service, "run_due_jobs") as due, patch.object(self.service, "run_periodic_login_check") as check, patch("application.publishing.manual_publish_service.login_check_interval_seconds", side_effect=[300, 0, 300, 300]), patch("application.publishing.manual_publish_service.time.monotonic", side_effect=[0, 400, 500, 801]):
            self.service._scheduler_loop()
        self.assertEqual(due.call_count, 4)
        check.assert_called_once_with(force=True)

    def test_submit_rejects_platform_not_enabled_on_profile(self):
        request = ManualPublishRequest(
            file_paths=(str(self.video_a),),
            caption="Caption",
            targets=(ManualPublishTarget("2", ("facebook",)),),
        )
        with self.assertRaisesRegex(ValueError, "chưa bật nền tảng"):
            self.service.submit(request)

    def test_each_video_keeps_its_own_caption_and_schedule(self):
        future = datetime.now(timezone.utc) + timedelta(hours=2)
        request = ManualPublishRequest(
            items=(
                ManualPublishItem(str(self.video_a), "Caption A"),
                ManualPublishItem(str(self.video_b), "Caption B", future.isoformat()),
            ),
            targets=(ManualPublishTarget("2", ("tiktok",)),),
        )
        with patch.object(
            self.ingest,
            "submit",
            side_effect=lambda item: {"accepted": True, "job": {}},
        ) as submit:
            result = self.service.submit(request)

        first, second = [call.args[0] for call in submit.call_args_list]
        self.assertEqual(first.description, "Caption A")
        self.assertEqual(first.scheduled_at, "")
        self.assertEqual(second.description, "Caption B")
        self.assertTrue(second.scheduled_at.endswith("Z"))
        self.assertEqual(result["immediate_count"], 1)
        self.assertEqual(result["scheduled_count"], 1)

    def test_scheduler_starts_only_jobs_that_are_due(self):
        future = datetime.now(timezone.utc) + timedelta(hours=1)
        destination = self.root / "managed.mp4"
        request = ManualPublishRequest(
            items=(ManualPublishItem(str(self.video_a), "Caption", future.isoformat()),),
            targets=(ManualPublishTarget("2", ("tiktok",)),),
        )
        with patch(
            "application.publishing.extension_upload_service.get_tracking_download_path",
            return_value=str(destination),
        ):
            result = self.service.submit(request)

        job = result["jobs"][0]["job"]
        self.assertEqual(job["status"], "scheduled")
        with patch.object(self.ingest, "start_scheduled_job", return_value=job) as start:
            self.assertEqual(
                self.service.run_due_jobs(now=future - timedelta(seconds=1)),
                0,
            )
            self.assertEqual(
                self.service.run_due_jobs(now=future + timedelta(seconds=1)),
                1,
            )
        start.assert_called_once_with("2", job["video_id"])

    def test_scheduled_job_waits_for_a_confirmed_sign_in(self):
        from core import account_alerts

        future = datetime.now(timezone.utc) + timedelta(hours=1)
        destination = self.root / "managed.mp4"
        request = ManualPublishRequest(
            items=(ManualPublishItem(str(self.video_a), "Caption", future.isoformat()),),
            targets=(ManualPublishTarget("2", ("tiktok",)),),
        )
        with patch("application.publishing.extension_upload_service.get_tracking_download_path",
                   return_value=str(destination)):
            result = self.service.submit(request)
        job = result["jobs"][0]["job"]
        due = future + timedelta(seconds=1)
        account_alerts.report_account_issue("2", "tiktok", "comments", "Đang có CAPTCHA.")
        with patch.object(self.ingest, "start_scheduled_job", return_value=job) as start:
            self.assertEqual(self.service.run_due_jobs(now=due), 0)
            start.assert_not_called()
            self.assertIn("chờ xác minh", self.ingest.jobs.get_job("2", job["video_id"])["last_error"])
            self.assertTrue(account_alerts.ALERTS.verify("2", "tiktok", account_alerts.verification_hold("2", "tiktok")))
            self.assertEqual(self.service.run_due_jobs(now=due), 1)
        start.assert_called_once_with("2", job["video_id"])

    def _submit_scheduled(self, hours=1):
        future = datetime.now(timezone.utc) + timedelta(hours=hours)
        destination = self.root / "managed.mp4"
        request = ManualPublishRequest(
            items=(ManualPublishItem(str(self.video_a), "Caption", future.isoformat()),),
            targets=(ManualPublishTarget("2", ("tiktok",)),),
        )
        with patch(
            "application.publishing.extension_upload_service.get_tracking_download_path",
            return_value=str(destination),
        ):
            return self.service.submit(request)["jobs"][0]["job"]

    def test_reschedule_moves_a_waiting_video_to_the_new_time(self):
        job = self._submit_scheduled()
        later = datetime.now(timezone.utc) + timedelta(days=3)

        updated = self.service.reschedule("2", job["video_id"], later.isoformat())

        self.assertEqual(updated["status"], "scheduled")
        self.assertEqual(updated["scheduled_at"], later.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(self.ingest.jobs.get_job("2", job["video_id"])["scheduled_at"], updated["scheduled_at"])

    def test_publish_now_sets_the_time_to_this_moment_and_the_scheduler_starts_it(self):
        job = self._submit_scheduled(hours=48)

        updated = self.service.reschedule("2", job["video_id"], publish_now=True)

        scheduled = datetime.fromisoformat(updated["scheduled_at"].replace("Z", "+00:00"))
        self.assertLess(abs((datetime.now(timezone.utc) - scheduled).total_seconds()), 5)
        with patch.object(self.ingest, "start_scheduled_job", return_value=updated) as start:
            self.assertEqual(self.service.run_due_jobs(), 1)
        start.assert_called_once_with("2", job["video_id"])

    def test_reschedule_rejects_a_time_in_the_past_and_finished_videos(self):
        job = self._submit_scheduled()

        with self.assertRaises(ValueError):
            self.service.reschedule("2", job["video_id"], (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat())
        with self.assertRaises(ValueError):
            self.service.reschedule("2", job["video_id"], "")
        with self.assertRaises(KeyError):
            self.service.reschedule("2", "missing", (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat())

        self.ingest.jobs.set_status("2", job["video_id"], "completed")
        with self.assertRaises(RuntimeError):
            self.service.reschedule("2", job["video_id"], (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat())

    def test_overdue_video_is_moved_to_a_new_slot_instead_of_posted_late(self):
        job = self._submit_scheduled(hours=1)
        original = datetime.fromisoformat(job["scheduled_at"].replace("Z", "+00:00"))

        with patch.object(self.ingest, "start_scheduled_job") as start:
            self.assertEqual(self.service.run_due_jobs(now=original + timedelta(hours=5)), 0)

        start.assert_not_called()
        moved = self.ingest.jobs.get_job("2", job["video_id"])
        self.assertEqual(moved["status"], "scheduled")
        self.assertGreater(
            datetime.fromisoformat(moved["scheduled_at"].replace("Z", "+00:00")),
            original + timedelta(hours=5),
        )

    def test_slightly_late_video_still_starts_now(self):
        job = self._submit_scheduled(hours=1)
        original = datetime.fromisoformat(job["scheduled_at"].replace("Z", "+00:00"))

        with patch.object(self.ingest, "start_scheduled_job", return_value=job) as start:
            self.assertEqual(self.service.run_due_jobs(now=original + timedelta(minutes=20)), 1)

        start.assert_called_once()

    def test_overdue_video_with_no_room_goes_back_to_unscheduled(self):
        job = self._submit_scheduled(hours=1)
        original = datetime.fromisoformat(job["scheduled_at"].replace("Z", "+00:00"))

        with patch("application.publishing.calendar_service.CalendarService.plan", return_value={
            "assignments": [], "unplaced": [], "warnings": [],
        }):
            self.service.run_due_jobs(now=original + timedelta(hours=5))

        self.assertEqual(self.ingest.jobs.get_job("2", job["video_id"])["status"], "unscheduled")

    def test_submit_creates_jobs_even_when_ready_check_fails_and_checks_afterwards(self):
        self.ready_check.ensure_ready.return_value = {
            "ready": False,
            "message": "TikTok đã hết phiên đăng nhập.",
            "checks": [],
        }
        destination = self.root / "managed-not-ready.mp4"
        request = ManualPublishRequest(
            items=(ManualPublishItem(str(self.video_a), "Caption"),),
            targets=(ManualPublishTarget("2", ("tiktok",)),),
        )

        with patch(
            "application.publishing.extension_upload_service.get_tracking_download_path",
            return_value=str(destination),
        ):
            result = self.service.submit(request)

        self.assertTrue(result["ok"])
        self.assertEqual(len(result["jobs"]), 1)
        self.ready_check.ensure_ready.assert_not_called()
        # A video that goes out right now is not pre-checked: a check opening the same browser breaks the upload.
        self.ready_check.start_checks.assert_not_called()

    def test_scheduled_job_is_checked_in_the_background_after_creation(self):
        future = datetime.now(timezone.utc) + timedelta(hours=1)
        destination = self.root / "managed-scheduled-check.mp4"
        request = ManualPublishRequest(
            items=(ManualPublishItem(str(self.video_a), "Caption", future.isoformat()),),
            targets=(ManualPublishTarget("2", ("tiktok",)),),
        )
        with patch(
            "application.publishing.extension_upload_service.get_tracking_download_path",
            return_value=str(destination),
        ):
            self.service.submit(request)
        self.ready_check.start_checks.assert_called_once()

    def test_retry_only_checks_the_platforms_that_have_not_posted_yet(self):
        job = {"enabled_platforms": ["tiktok", "youtube"], "source_key": LOCAL_SOURCE_KEY,
               "platforms": {"tiktok": {"status": "failed"}, "youtube": {"status": "success"}}}
        with patch.object(self.ingest.jobs, "get_job", return_value=job), patch.object(
            self.ingest, "retry_imported_job", return_value={"ok": True}
        ):
            self.service.retry("2", "v1")
        self.assertEqual(self.ready_check.ensure_ready.call_args.args[1], ("tiktok",))

    def test_due_job_waits_when_account_is_not_ready(self):
        future = datetime.now(timezone.utc) + timedelta(hours=1)
        destination = self.root / "managed-waiting.mp4"
        request = ManualPublishRequest(
            items=(ManualPublishItem(str(self.video_a), "Caption", future.isoformat()),),
            targets=(ManualPublishTarget("2", ("tiktok",)),),
        )
        with patch(
            "application.publishing.extension_upload_service.get_tracking_download_path",
            return_value=str(destination),
        ):
            result = self.service.submit(request)

        job = result["jobs"][0]["job"]
        self.ready_check.ensure_ready.return_value = {
            "ready": False,
            "message": "TikTok đã hết phiên đăng nhập.",
            "checks": [],
        }
        with patch.object(self.ingest, "start_scheduled_job") as start:
            self.assertEqual(self.service.run_due_jobs(now=future + timedelta(seconds=1)), 0)

        start.assert_not_called()
        waiting = self.ingest.jobs.get_job("2", job["video_id"])
        self.assertEqual(waiting["status"], "scheduled")
        self.assertIn("kiểm tra sẵn sàng", waiting["last_error"])

    def test_scheduler_preflights_ready_check_ten_minutes_early(self):
        future = datetime.now(timezone.utc) + timedelta(hours=1)
        destination = self.root / "managed-preflight.mp4"
        request = ManualPublishRequest(
            items=(ManualPublishItem(str(self.video_a), "Caption", future.isoformat()),),
            targets=(ManualPublishTarget("2", ("tiktok",)),),
        )
        with patch(
            "application.publishing.extension_upload_service.get_tracking_download_path",
            return_value=str(destination),
        ):
            result = self.service.submit(request)

        job = result["jobs"][0]["job"]
        self.ready_check.ensure_ready.reset_mock()
        with patch.object(self.ingest, "start_scheduled_job") as start:
            self.assertEqual(
                self.service.run_due_jobs(now=future - timedelta(minutes=9)),
                0,
            )

        self.ready_check.ensure_ready.assert_called_once_with(
            "2",
            ("tiktok",),
            force=False,
        )
        start.assert_not_called()
        self.assertEqual(
            self.ingest.jobs.get_job("2", job["video_id"])["status"],
            "scheduled",
        )

    def test_delete_hides_scheduled_job_and_preserves_original_video(self):
        future = datetime.now(timezone.utc) + timedelta(hours=1)
        destination = self.root / "managed-delete.mp4"
        request = ManualPublishRequest(
            items=(ManualPublishItem(str(self.video_a), "Caption", future.isoformat()),),
            targets=(ManualPublishTarget("2", ("tiktok",)),),
        )
        with patch(
            "application.publishing.extension_upload_service.get_tracking_download_path",
            return_value=str(destination),
        ):
            result = self.service.submit(request)

        job = result["jobs"][0]["job"]
        deleted = self.service.delete("2", job["video_id"])

        self.assertTrue(deleted["dismissed_at"])
        self.assertEqual(self.service.list_jobs()["total"], 0)
        self.assertTrue(self.video_a.is_file())
        self.assertTrue(destination.is_file())


if __name__ == "__main__":
    unittest.main()
