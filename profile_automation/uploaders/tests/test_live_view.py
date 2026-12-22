import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from services.browser import live_view


class LiveViewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patcher = patch.object(live_view, "live_dir", return_value=self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_shows_the_step_and_picture_while_running_then_how_it_ended(self):
        page = Mock(url="https://www.facebook.com/post/create")
        page.screenshot.return_value = b"jpeg"
        seen = []

        @live_view.tracked("facebook")
        def upload(self, video_path, video, profile):
            live_view.note(4, "Đang chờ tải lên 100%%.")
            live_view.watch(page, "facebook_3")
            live_view.tick()
            seen.extend(live_view.snapshot())
            live_view.stop()
            return False

        self.assertFalse(upload(None, "a.mp4", None, {"id": "3"}))

        self.assertEqual(seen[0]["status"], "running")
        self.assertEqual(seen[0]["message"], "Đang chờ tải lên 100%.")
        self.assertEqual(seen[0]["image"], "data:image/jpeg;base64,anBlZw==")
        self.assertEqual(live_view.snapshot()[0]["status"], "failed")

    def _shots_for(self, notes, *, ticks_between=3):
        """Run ``notes`` ((step, message, level) each followed by some waits); return how many pictures were taken."""
        page = Mock(url="https://www.tiktok.com/tiktokstudio/upload")
        page.screenshot.return_value = b"jpeg"
        live_view.begin("tiktok", "5")
        self.addCleanup(live_view.finish, True)
        live_view.watch(page, "tiktok_5")
        for step, message, level in notes:
            live_view.note(step, message, level=level)
            for _ in range(ticks_between):
                live_view.tick()
        return page.screenshot.call_count

    def test_waiting_inside_one_step_takes_no_extra_pictures(self):
        with patch.object(live_view, "MIN_GAP_SECONDS", 0), patch.object(live_view, "HEARTBEAT_SECONDS", 0):
            shots = self._shots_for(
                [(6, "Đang chờ kiểm tra (%s/120 giây)." % n, "info") for n in range(0, 120, 10)]
            )
        self.assertEqual(shots, 1)  # only for entering step 6

    def test_each_new_step_gets_a_picture(self):
        with patch.object(live_view, "MIN_GAP_SECONDS", 0), patch.object(live_view, "HEARTBEAT_SECONDS", 0):
            shots = self._shots_for([(3, "a", "info"), (4, "b", "info"), (5, "c", "info")])
        self.assertEqual(shots, 3)

    def test_a_warning_in_the_same_step_gets_a_picture(self):
        with patch.object(live_view, "MIN_GAP_SECONDS", 0), patch.object(live_view, "HEARTBEAT_SECONDS", 0):
            shots = self._shots_for(
                [(4, "Đang kiểm tra CAPTCHA.", "info"), (4, "Phát hiện CAPTCHA.", "warning"),
                 (4, "Vẫn đang chờ CAPTCHA.", "info"), (4, "Vẫn đang chờ CAPTCHA.", "info")]
            )
        self.assertEqual(shots, 2)  # the step, then the CAPTCHA; the repeated waiting adds none

    def test_the_final_picture_is_always_taken(self):
        page = Mock(url="https://www.tiktok.com/tiktokstudio/upload")
        page.screenshot.return_value = b"jpeg"
        live_view.begin("tiktok", "5")
        self.addCleanup(live_view.finish, True)
        live_view.watch(page, "tiktok_5")
        live_view.tick()  # first picture
        before = page.screenshot.call_count
        live_view.tick()
        self.assertEqual(page.screenshot.call_count, before)  # nothing new, nothing taken
        live_view.stop()
        self.assertEqual(page.screenshot.call_count, before + 1)

    def test_a_silent_page_gets_a_heartbeat_picture(self):
        page = Mock(url="https://www.tiktok.com/tiktokstudio/upload")
        page.screenshot.return_value = b"jpeg"
        live_view.begin("tiktok", "5")
        self.addCleanup(live_view.finish, True)
        live_view.watch(page, "tiktok_5")
        live_view.tick()
        before = page.screenshot.call_count
        with patch.object(live_view.time, "monotonic", return_value=live_view.time.monotonic() + 61):
            live_view.tick()
        self.assertEqual(page.screenshot.call_count, before + 1)

    def _watched_page(self):
        page = Mock(url="https://www.tiktok.com/tiktokstudio/upload")
        page.screenshot.return_value = b"jpeg"
        live_view.begin("tiktok", "5")
        self.addCleanup(live_view.finish, True)
        self.addCleanup(live_view._watched_until.clear)
        live_view.watch(page, "tiktok_5")
        live_view.tick()  # first picture
        page.screenshot.reset_mock()
        return page

    def _ticks_over(self, seconds, *, look_at=""):
        """One tick every 0.25s for ``seconds``, with the enlarged view (if any) asking every second."""
        start = live_view.time.monotonic()
        with patch.object(live_view.time, "monotonic") as clock:
            for quarter in range(1, int(seconds * 4) + 1):
                clock.return_value = start + quarter / 4
                if look_at and quarter % 4 == 1:
                    live_view.look(look_at)
                live_view.tick()

    def test_only_the_enlarged_upload_gets_a_picture_every_second(self):
        page = self._watched_page()
        self._ticks_over(10, look_at="facebook_5")
        self.assertEqual(page.screenshot.call_count, 0)
        self._ticks_over(10, look_at="tiktok_5")
        self.assertIn(page.screenshot.call_count, (9, 10))

    def test_the_page_with_every_screen_gets_a_picture_every_two_seconds(self):
        page = self._watched_page()
        start = live_view.time.monotonic()
        with patch.object(live_view.time, "monotonic") as clock:
            for quarter in range(1, 41):
                clock.return_value = start + quarter / 4
                if quarter % 8 == 1:
                    live_view.look_at_all()
                live_view.tick()
        self.assertIn(page.screenshot.call_count, (4, 5))

    def test_finished_uploads_still_leave_the_page_with_every_screen(self):
        self._finished("tiktok_1", seconds_ago=live_view.FINISHED_KEEP_SECONDS - 5)
        self.assertEqual(len(live_view.look_at_all()), 1)
        self._finished("tiktok_1", seconds_ago=live_view.FINISHED_KEEP_SECONDS + 5)
        self.assertEqual(live_view.look_at_all(), [])

    def test_the_fast_pace_ends_soon_after_the_enlarged_view_closes(self):
        page = self._watched_page()
        live_view.look("tiktok_5")
        self._ticks_over(30)  # nobody asks again
        self.assertLessEqual(page.screenshot.call_count, 3)

    def test_a_stuck_page_is_not_retried_every_second(self):
        page = self._watched_page()
        page.screenshot.side_effect = TimeoutError("stuck")
        self._ticks_over(20, look_at="tiktok_5")
        self.assertLessEqual(page.screenshot.call_count, 2)

    def _finished(self, name, *, seconds_ago):
        state = {"platform": "tiktok", "status": "done", "updated_at": live_view.time.time() - seconds_ago}
        (self.folder / f"{name}.json").write_text(json.dumps(state), encoding="utf-8")
        (self.folder / f"{name}.jpg").write_bytes(b"jpeg")

    def _files(self):
        return sorted(path.name for path in self.folder.iterdir())

    def test_files_are_deleted_once_the_upload_leaves_the_view(self):
        self._finished("tiktok_1", seconds_ago=live_view.FINISHED_KEEP_SECONDS + 5)
        self._finished("tiktok_2", seconds_ago=5)
        (self.folder / "youtube_3.jpg").write_bytes(b"orphan")

        self.assertEqual([shot["name"] for shot in live_view.snapshot()], ["tiktok_2"])
        self.assertEqual(self._files(), ["tiktok_2.jpg", "tiktok_2.json"])

    def test_a_result_someone_is_looking_at_is_kept_until_they_close_it(self):
        self.addCleanup(live_view._watched_until.clear)
        self._finished("tiktok_1", seconds_ago=live_view.FINISHED_KEEP_SECONDS + 5)

        self.assertEqual(live_view.look("tiktok_1")["status"], "done")
        self.assertEqual(len(live_view.snapshot()), 1)
        live_view._watched_until.clear()
        self.assertEqual(live_view.snapshot(), [])
        self.assertEqual(self._files(), [])

    def test_a_long_silent_upload_keeps_its_files(self):
        self._watched_page()
        later = live_view.time.time() + live_view.RUNNING_STALE_SECONDS + 5
        with patch.object(live_view.time, "time", return_value=later):
            self.assertEqual(live_view.snapshot(), [])
        self.assertEqual(self._files(), ["tiktok_5.jpg", "tiktok_5.json"])

    def test_looking_at_an_unknown_name_returns_nothing(self):
        self.addCleanup(live_view._watched_until.clear)
        self.assertIsNone(live_view.look("..\\secret"))

    def test_a_new_upload_drops_the_previous_picture(self):
        (self.folder / "tiktok_1.jpg").write_bytes(b"old")
        live_view.begin("tiktok", "1")
        self.addCleanup(live_view.finish, True)

        self.assertEqual(live_view.snapshot()[0]["image"], "")

    def test_leftovers_of_an_earlier_run_are_not_shown(self):
        state = {"platform": "youtube", "status": "running", "updated_at": live_view._STARTED_AT - 1}
        (self.folder / "youtube_1.json").write_text(json.dumps(state), encoding="utf-8")

        self.assertEqual(live_view.snapshot(), [])


if __name__ == "__main__":
    unittest.main()
