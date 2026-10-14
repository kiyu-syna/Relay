import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.publishing import video_thumbnail


class VideoThumbnailTests(unittest.TestCase):
    def test_missing_video_has_no_thumbnail(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(video_thumbnail.thumbnail_for(Path(directory) / "none.mp4", directory))

    def test_cached_thumbnail_is_reused_without_running_ffmpeg(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "video.mp4"
            video.write_bytes(b"video")
            cache = Path(directory) / "cache"
            cache.mkdir()
            cached = cache / video_thumbnail._cache_name(video)
            cached.write_bytes(b"jpeg")

            with patch.object(video_thumbnail.subprocess, "run") as run:
                self.assertEqual(video_thumbnail.thumbnail_for(video, cache), cached)

            run.assert_not_called()

    def test_ffmpeg_failure_returns_none_and_leaves_no_file(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "video.mp4"
            video.write_bytes(b"not a video")
            cache = Path(directory) / "cache"

            with (
                patch.object(video_thumbnail, "_resolve_ffmpeg", return_value="ffmpeg"),
                patch.object(
                    video_thumbnail.subprocess,
                    "run",
                    side_effect=video_thumbnail.subprocess.CalledProcessError(1, "ffmpeg"),
                ),
            ):
                self.assertIsNone(video_thumbnail.thumbnail_for(video, cache))

            self.assertEqual(list(cache.glob("*.jpg")), [])

    def test_changed_file_gets_a_new_cache_name(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "video.mp4"
            video.write_bytes(b"one")
            first = video_thumbnail._cache_name(video)
            video.write_bytes(b"two-longer")

            self.assertNotEqual(first, video_thumbnail._cache_name(video))


if __name__ == "__main__":
    unittest.main()
