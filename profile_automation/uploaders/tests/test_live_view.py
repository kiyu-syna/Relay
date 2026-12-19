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
