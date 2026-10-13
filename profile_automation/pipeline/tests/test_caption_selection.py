import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from profile_automation.pipeline.downloads import captions


class CaptionSelectionTests(unittest.TestCase):
    def test_default_caption_is_used_without_telegram(self):
        video = SimpleNamespace(aweme_id="123", desc="Mô tả gốc")
        profile = {
            "default_caption": "Mô tả mặc định #valorant",
            "caption_options": {"douyin_use_original_desc": False},
        }

        caption = captions.resolve_runtime_caption(
            profile,
            "2",
            video,
            source_platform="douyin",
        )

        self.assertEqual(caption, "Mô tả mặc định #valorant")

    def test_source_caption_is_used_when_enabled(self):
        video = SimpleNamespace(aweme_id="123", desc="Mô tả Douyin gốc")
        profile = {
            "default_caption": "Mô tả mặc định",
            "caption_options": {"douyin_use_original_desc": True},
        }

        caption = captions.resolve_runtime_caption(
            profile,
            "2",
            video,
            source_platform="douyin",
        )

        self.assertEqual(caption, "Mô tả Douyin gốc")

    def test_source_caption_is_fallback_when_default_is_empty(self):
        video = SimpleNamespace(aweme_id="123", desc="Mô tả gốc")
        profile = {
            "default_caption": "",
            "caption_options": {"douyin_use_original_desc": False},
        }

        caption = captions.resolve_runtime_caption(
            profile,
            "2",
            video,
            source_platform="douyin",
        )

        self.assertEqual(caption, "Mô tả gốc")

    def test_auto_translate_replaces_original_caption(self):
        video = SimpleNamespace(aweme_id="123", desc="你好 #游戏")
        profile = {
            "caption_options": {
                "douyin_use_original_desc": True,
                "auto_translate": True,
                "translate_prompt": "Dịch sang tiếng Việt",
            },
        }

        with patch(
            "services.translation.caption_translation_service.translate_caption",
            return_value="Xin chào #game",
        ) as translate:
            caption = captions.resolve_runtime_caption(
                profile, "2", video, source_platform="douyin"
            )

        self.assertEqual(caption, "Xin chào #game")
        translate.assert_called_once_with("你好 #游戏", "Dịch sang tiếng Việt")
        # Uploaders must not fall back to the raw source text.
        self.assertFalse(captions.use_source_original_caption(profile, "douyin"))

    def test_auto_translate_failure_falls_back_to_original_caption(self):
        video = SimpleNamespace(aweme_id="123", desc="你好")
        profile = {"caption_options": {"auto_translate": True}}

        with patch(
            "services.translation.caption_translation_service.translate_caption",
            side_effect=RuntimeError("API lỗi"),
        ):
            caption = captions.resolve_runtime_caption(
                profile, "2", video, source_platform="douyin"
            )

        self.assertEqual(caption, "你好")

    def test_default_captions_list_loops_sequentially(self):
        captions.reset_caption_rotation("test_profile_99")
        profile = {
            "default_captions": [
                "Caption A #gym",
                "Caption B #fitness",
                "Caption C #motivation",
            ],
            "caption_options": {"douyin_use_original_desc": False},
        }

        v1 = SimpleNamespace(aweme_id="v1", desc="gốc 1")
        v2 = SimpleNamespace(aweme_id="v2", desc="gốc 2")
        v3 = SimpleNamespace(aweme_id="v3", desc="gốc 3")
        v4 = SimpleNamespace(aweme_id="v4", desc="gốc 4")

        c1 = captions.resolve_runtime_caption(profile, "test_profile_99", v1)
        c2 = captions.resolve_runtime_caption(profile, "test_profile_99", v2)
        c3 = captions.resolve_runtime_caption(profile, "test_profile_99", v3)
        c4 = captions.resolve_runtime_caption(profile, "test_profile_99", v4)

        self.assertEqual(c1, "Caption A #gym")
        self.assertEqual(c2, "Caption B #fitness")
        self.assertEqual(c3, "Caption C #motivation")
        self.assertEqual(c4, "Caption A #gym")  # Loops back to first caption

    def test_get_profile_captions_fallback(self):
        self.assertEqual(
            captions.get_profile_captions({"default_captions": ["One", "  ", "Two"]}),
            ["One", "Two"],
        )
        self.assertEqual(
            captions.get_profile_captions({"default_caption": "Single"}),
            ["Single"],
        )
        self.assertEqual(
            captions.get_profile_captions({}),
            [],
        )


class DownloadPathTests(unittest.TestCase):
    def test_default_folder_is_under_the_users_videos(self):
        path = captions.get_tracking_download_path("3", "777")

        self.assertIn("Tracking Douyin", path)
        self.assertTrue(path.endswith("[Profile 3]_777.mp4"))

    def test_chosen_folder_is_used_for_douyin_and_tiktok(self):
        douyin = captions.get_tracking_download_path("3", "777", "D:/Relay/SW")
        tiktok = captions.get_tiktok_tracking_download_path("3", "888", "D:/Relay/SW")

        self.assertEqual(douyin, os.path.normpath("D:/Relay/SW/[Profile 3]_777.mp4"))
        self.assertEqual(tiktok, os.path.normpath("D:/Relay/SW/[Profile 3]_888.mp4"))

    def test_blank_folder_falls_back_to_the_default(self):
        self.assertEqual(
            captions.get_tracking_download_path("3", "777", "   "),
            captions.get_tracking_download_path("3", "777"),
        )


if __name__ == "__main__":
    unittest.main()
