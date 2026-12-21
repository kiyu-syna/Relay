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
