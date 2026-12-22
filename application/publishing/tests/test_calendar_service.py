import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from application.publishing.calendar_service import CalendarService
from application.publishing.extension_upload_service import ExtensionUploadService
from application.publishing.manual_publish_service import (
    ManualPublishItem,
    ManualPublishRequest,
    ManualPublishService,
    ManualPublishTarget,
)
from application.tracking.profile_management_service import ProfileManagementService
from application.workflows.video_job_store import VideoJobStore


class CalendarServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.profiles = ProfileManagementService(self.root / "profiles", self.root / "state")
        profile = self.profiles.create("2", "Creator")
        profile["tiktok"]["enabled"] = True
        profile["tiktok"]["daily_limit"] = 2
        profile["youtube"]["enabled"] = True
        self.profiles.save("2", profile)
        self.ingest = ExtensionUploadService(VideoJobStore(str(self.root / "jobs.json")), self.profiles)
        ready = Mock()
        ready.profile_states.return_value = {}
        ready.ensure_ready.return_value = {"ready": True, "message": "", "checks": []}
        self.manual = ManualPublishService(self.ingest, ready)
        self.calendar = CalendarService(self.manual)
        self.counter = 0

    def _video(self):
        self.counter += 1
        path = self.root / f"video{self.counter}.mp4"
        path.write_bytes(b"video")
        return path

    def _submit(self, *, scheduled_at="", hold=False, platforms=("tiktok",)):
        path = self._video()
        destination = self.root / f"managed{self.counter}.mp4"
        request = ManualPublishRequest(
            items=(ManualPublishItem(str(path), "Caption", scheduled_at),),
            targets=(ManualPublishTarget("2", tuple(platforms)),),
            hold_unscheduled=hold,
        )
        with patch(
            "application.publishing.extension_upload_service.get_tracking_download_path",
            return_value=str(destination),
        ), patch.object(self.ingest, "_start_processing", return_value=True) as start:
            result = self.manual.submit(request)
        return result["jobs"][0]["job"], start

    @staticmethod
    def _in(days, hour=17):
        moment = datetime.now().astimezone() + timedelta(days=days)  # local, like the days of the calendar
        return moment.replace(hour=hour, minute=0, second=0, microsecond=0).isoformat()

    def test_held_video_waits_unscheduled_and_nothing_starts(self):
        job, start = self._submit(hold=True)

        self.assertEqual(job["status"], "unscheduled")
        self.assertEqual(job["scheduled_at"], "")
        start.assert_not_called()
        self.assertEqual(self.ingest.resume_pending_jobs(), 0)
        self.assertEqual(self.manual.run_due_jobs(), 0)
        overview = self.calendar.overview()
        self.assertEqual([item["video_id"] for item in overview["unscheduled"]], [job["video_id"]])

    def test_overview_lists_scheduled_videos_in_range_and_profile_settings(self):
        near, _ = self._submit(scheduled_at=self._in(2))
        far, _ = self._submit(scheduled_at=self._in(40))

        start = datetime.now(timezone.utc).isoformat()
        end = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
        overview = self.calendar.overview(start, end)

        self.assertEqual([item["video_id"] for item in overview["items"]], [near["video_id"]])
        settings = overview["profiles"]["2"]
        self.assertEqual(settings["name"], "Creator")
        self.assertEqual(settings["daily_limits"]["tiktok"], 2)
        self.assertEqual(settings["publish_hours"], ["17:00"])
        self.assertIn("tiktok", settings["enabled_platforms"])
        self.assertNotIn(far["video_id"], [item["video_id"] for item in overview["items"]])

    def test_move_schedules_a_parked_video_and_can_park_it_again(self):
        job, _ = self._submit(hold=True)
        when = self._in(3)

        result = self.calendar.move([{"profile_id": "2", "video_id": job["video_id"], "scheduled_at": when}])

        self.assertTrue(result["applied"])
        self.assertEqual(result["moved"][0]["status"], "scheduled")
        back = self.calendar.move([{"profile_id": "2", "video_id": job["video_id"], "scheduled_at": None}])
        self.assertEqual(back["moved"][0]["status"], "unscheduled")
        self.assertEqual(back["moved"][0]["scheduled_at"], "")

    def test_move_warns_before_going_over_the_daily_limit_and_applies_when_allowed(self):
        a, _ = self._submit(scheduled_at=self._in(5, 10))
        b, _ = self._submit(scheduled_at=self._in(5, 12))
        c, _ = self._submit(hold=True)
        target = self._in(5, 15)

        refused = self.calendar.move([{"profile_id": "2", "video_id": c["video_id"], "scheduled_at": target}])
        self.assertFalse(refused["applied"])
        self.assertEqual(refused["warnings"][0]["type"], "over_limit")
        self.assertEqual(refused["warnings"][0]["limit"], 2)
        self.assertEqual(self.ingest.jobs.get_job("2", c["video_id"])["status"], "unscheduled")

        forced = self.calendar.move(
            [{"profile_id": "2", "video_id": c["video_id"], "scheduled_at": target}], allow_over_limit=True
        )
        self.assertTrue(forced["applied"])
        self.assertEqual(self.ingest.jobs.get_job("2", c["video_id"])["status"], "scheduled")

    def test_moving_within_the_same_day_does_not_count_the_video_twice(self):
        a, _ = self._submit(scheduled_at=self._in(5, 10))
        b, _ = self._submit(scheduled_at=self._in(5, 12))

        result = self.calendar.move([{"profile_id": "2", "video_id": a["video_id"], "scheduled_at": self._in(5, 20)}])

        self.assertTrue(result["applied"])
        self.assertEqual(result["warnings"], [])

    def test_move_is_all_or_nothing_and_refuses_finished_or_past_times(self):
        waiting, _ = self._submit(hold=True)
        done, _ = self._submit(scheduled_at=self._in(4))
        self.ingest.jobs.set_status("2", done["video_id"], "completed")

        with self.assertRaises(RuntimeError):
            self.calendar.move(
                [
                    {"profile_id": "2", "video_id": waiting["video_id"], "scheduled_at": self._in(6)},
                    {"profile_id": "2", "video_id": done["video_id"], "scheduled_at": self._in(6)},
                ]
            )
        self.assertEqual(self.ingest.jobs.get_job("2", waiting["video_id"])["status"], "unscheduled")
        with self.assertRaises(ValueError):
            self.calendar.move([{"profile_id": "2", "video_id": waiting["video_id"], "scheduled_at": self._in(-2)}])
        with self.assertRaises(KeyError):
            self.calendar.move([{"profile_id": "2", "video_id": "missing", "scheduled_at": self._in(6)}])

    def test_plan_respects_the_daily_limit_and_existing_posts(self):
        existing, _ = self._submit(scheduled_at=self._in(2, 9))
        parked = [self._submit(hold=True)[0]["video_id"] for _ in range(3)]
        start = (datetime.now().astimezone() + timedelta(days=2)).date()

        plan = self.calendar.plan(
            [{"profile_id": "2", "video_id": vid} for vid in parked],
            start_day=start,
            per_day=3,
            hours=["10:00", "14:00", "18:00"],
        )

        per_day: dict[str, int] = {}
        for item in plan["assignments"]:
            per_day[item["local_date"]] = per_day.get(item["local_date"], 0) + 1
        self.assertEqual(len(plan["assignments"]), 3)
        self.assertTrue(all(count <= 1 for date_, count in per_day.items() if date_ == start.isoformat()))
        self.assertLessEqual(max(per_day.values()), 2)
        self.assertEqual(plan["unplaced"], [])

    def test_plan_ignores_videos_it_does_not_know(self):
        plan = self.calendar.plan(
            [{"profile_id": "2", "video_id": "nope"}], start_day=date.today() + timedelta(days=1), hours=["17:00"]
        )
        self.assertEqual(plan["assignments"], [])


if __name__ == "__main__":
    unittest.main()
