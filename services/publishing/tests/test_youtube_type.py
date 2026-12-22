"""Shorts or regular: YouTube decides by shape and length, so only a short landscape video leaves a choice."""
import unittest
from unittest.mock import patch

from services.publishing import youtube_shorts_converter as module


class YoutubeTypeTests(unittest.TestCase):
    def kind(self, chosen, width, height, seconds, rotation=0):
        info = {"width": width, "height": height, "duration": str(seconds), "rotation": rotation}
        with patch.object(module, "_probe_video", return_value=info):
            return module.youtube_type_for("a.mp4", chosen)

    def test_upright_and_square_videos_are_shorts_whatever_was_chosen(self):
        for size in ((1080, 1920), (1080, 1350), (1080, 1080)):
            self.assertEqual(self.kind("regular", *size, 30), "shorts")
        self.assertEqual(self.kind("regular", 1920, 1080, 30, rotation=-90), "shorts")

    def test_a_video_over_three_minutes_is_regular(self):
        self.assertEqual(self.kind("shorts", 1080, 1920, 181), "regular")
        self.assertEqual(self.kind("shorts", 1920, 1080, 600), "regular")
        self.assertEqual(self.kind("shorts", 1080, 1920, 180.02), "shorts")

    def test_a_short_landscape_video_follows_the_choice(self):
        for chosen in ("shorts", "regular"):
            self.assertEqual(self.kind(chosen, 1920, 1080, 30), chosen)

    def test_an_unreadable_file_follows_the_choice(self):
        with patch.object(module, "_probe_video", return_value={}):
            self.assertEqual(module.youtube_type_for("a.mp4", "regular"), "regular")


if __name__ == "__main__":
    unittest.main()
