import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from application.workflows import profile_worker as worker_module
from application.workflows.profile_worker import ProfileWorker, source_downloader
from application.workflows.video_job_store import VideoJobStore
from profile_automation.pipeline.downloads.captions import use_source_original_caption
from profile_automation.pipeline.downloads.social import SocialDownloadError, download_social_video
from profile_automation.watchers.social_profile_monitor import SocialProfileMonitor, SocialVideo


def _video(video_id="abc", platform="youtube"):
    return SocialVideo(video_id, f"https://www.youtube.com/shorts/{video_id}", "", 1, 0, 0, 0, "", "", platform=platform)


class SocialTrackingTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.profile = {"id": "5", "name": "Jett", "save_dir": self.temp.name, "tracking_sources": []}

    def worker(self):
        # Never the app's real queue.
        worker = ProfileWorker(self.profile)
        worker.job_store = VideoJobStore(Path(self.temp.name) / "jobs.json")
        return worker

    def test_youtube_facebook_instagram_sources_get_the_social_monitor(self):
        worker = ProfileWorker(self.profile)
        for platform in ("youtube", "facebook", "instagram"):
            monitor = worker._create_monitor(
                {"platform": platform, "unique_id": "acc", "source_key": f"{platform}_k", "shorts_only": False}
            )
            self.assertIsInstance(monitor, SocialProfileMonitor)
            self.assertEqual(monitor.platform, platform)
        self.assertFalse(monitor.shorts_only)

    def test_each_platform_has_its_downloader(self):
        self.assertIs(source_downloader("youtube"), download_social_video)
        self.assertIs(source_downloader("instagram"), download_social_video)
        self.assertIs(source_downloader("tiktok"), worker_module.download_tiktok_video_direct)
        self.assertIs(source_downloader("douyin"), worker_module.download_douyin_video_direct)

    def test_download_moves_the_file_to_its_tracking_path_and_cleans_up(self):
        def fake_download(url, directory, cancel=None):
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / "Short [abc].mp4"
            path.write_bytes(b"video")
            return {"path": str(path), "has_audio": True}

        with patch("services.media_ingest.video_download.download_link", side_effect=fake_download):
            path = download_social_video(_video(), "5", profile_config=self.profile)

        self.assertEqual(Path(path), Path(self.temp.name) / "[Profile 5]_abc.mp4")
        self.assertEqual(Path(path).read_bytes(), b"video")
        self.assertEqual(sorted(item.name for item in Path(self.temp.name).iterdir()), ["[Profile 5]_abc.mp4"])

    def test_a_failed_download_tells_why(self):
        from services.media_ingest.video_download import VideoDownloadError

        with patch(
            "services.media_ingest.video_download.download_link",
            side_effect=VideoDownloadError("Video này riêng tư hoặc cần đăng nhập, không thể tải."),
        ):
            with self.assertRaisesRegex(SocialDownloadError, "riêng tư"):
                download_social_video(_video(), "5", profile_config=self.profile)

        worker = self.worker()
        video = _video("xyz")
        worker.register_video(video, {"platform": "youtube", "source_key": "youtube_k"})
        with patch.object(
            worker_module, "download_social_video", side_effect=SocialDownloadError("Video không còn tồn tại.")
        ):
            path, failure = worker.download_video(video, "youtube", 100)
        self.assertEqual(path, "")
        self.assertIn("YouTube", failure["error"])
        self.assertIn("không còn tồn tại", failure["error"])

    def test_queued_social_videos_come_back_as_social_videos(self):
        worker = self.worker()
        source = {"platform": "instagram", "source_key": "instagram_k"}
        worker.register_video(_video("reel1", "instagram"), source)

        pending = worker.get_pending_videos(source)

        self.assertEqual(len(pending), 1)
        self.assertIsInstance(pending[0], SocialVideo)
        self.assertEqual(pending[0].platform, "instagram")

    def test_keep_original_caption_applies_to_the_new_platforms(self):
        profile = {"caption_options": {"tiktok_use_original_desc": True, "douyin_use_original_desc": True}}
        self.assertTrue(use_source_original_caption(profile, "youtube"))
        self.assertFalse(use_source_original_caption({"caption_options": {}}, "instagram"))


class ExtractorNamesTest(unittest.TestCase):
    def test_allowed_extractors_use_the_names_yt_dlp_matches(self):
        import re

        from services.media_ingest.video_download import ALLOWED_EXTRACTORS, extractor_patterns

        patterns = extractor_patterns(ALLOWED_EXTRACTORS)
        # Facebook reels, TikTok short links and X short links were never allowed under their class names.
        for name in ("facebook:reel", "vm.tiktok", "twitter:shortener", "youtube", "instagram"):
            self.assertTrue(any(re.fullmatch(pattern, name) for pattern in patterns), name)
        self.assertFalse(any(re.fullmatch(pattern, "youtube:tab") for pattern in patterns))


if __name__ == "__main__":
    unittest.main()
