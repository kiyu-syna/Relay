import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from profile_automation.uploaders import platform_pause
from profile_automation.uploaders.youtube_uploader import youtube_upload_limit_visible


class PlatformPauseTests(unittest.TestCase):
    def setUp(self):
        # Never touch the real pause file.
        self._tmp = tempfile.TemporaryDirectory()
        patcher = patch.object(
            platform_pause,
            "_file_path",
            return_value=Path(self._tmp.name) / "platform_pauses.json",
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_not_paused_by_default(self):
        self.assertEqual(platform_pause.pause_status("3", "youtube"), (0.0, ""))

    def test_pause_counts_down_and_expires(self):
        platform_pause.pause_platform("3", "youtube", seconds=3600, reason="giới hạn", now=1000)

        remaining, reason = platform_pause.pause_status("3", "youtube", now=1600)
        self.assertEqual(remaining, 3000)
        self.assertEqual(reason, "giới hạn")
        self.assertEqual(platform_pause.pause_status("3", "youtube", now=4601), (0.0, ""))

    def test_pause_is_per_profile_and_platform(self):
        platform_pause.pause_platform("3", "youtube", seconds=3600, now=1000)

        self.assertEqual(platform_pause.pause_status("3", "tiktok", now=1100)[0], 0.0)
        self.assertEqual(platform_pause.pause_status("4", "youtube", now=1100)[0], 0.0)

    def test_clear_pause(self):
        platform_pause.pause_platform("3", "youtube", seconds=3600, now=1000)
        platform_pause.clear_pause("3", "youtube")

        self.assertEqual(platform_pause.pause_status("3", "youtube", now=1100)[0], 0.0)


class YoutubeUploadLimitDetectionTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def page_with(count):
        page = MagicMock()
        page.get_by_text.return_value.count = AsyncMock(return_value=count)
        return page

    async def test_detects_the_banner_by_text(self):
        self.assertTrue(await youtube_upload_limit_visible(self.page_with(1)))

    async def test_no_banner(self):
        self.assertFalse(await youtube_upload_limit_visible(self.page_with(0)))

    async def test_a_broken_page_is_not_a_limit(self):
        page = MagicMock()
        page.get_by_text.side_effect = RuntimeError("closed")
        self.assertFalse(await youtube_upload_limit_visible(page))

    def test_pattern_matches_vietnamese_and_english_banners(self):
        from profile_automation.uploaders.youtube_uploader import YOUTUBE_UPLOAD_LIMIT_PATTERN as pattern

        self.assertTrue(pattern.search("Đã đạt giới hạn tải video lên hằng ngày"))
        self.assertTrue(pattern.search("Daily upload limit reached"))
        self.assertFalse(pattern.search("Đăng tải nhiều video hơn mỗi ngày"))


if __name__ == "__main__":
    unittest.main()
