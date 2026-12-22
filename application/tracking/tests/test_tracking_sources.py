import unittest

from application.tracking.sources import (
    get_tracking_sources,
    normalize_tiktok_unique_id,
    tracking_source_key,
    tracking_source_label,
)


class TrackingSourcesTests(unittest.TestCase):
    def test_douyin_source_key_matches_existing_state_files(self):
        profile = {
            "check_interval_minutes": 15,
            "tracking_sources": [
                {
                    "platform": "douyin",
                    "sec_uid": "douyin-sec",
                    "display_name": "Douyin A",
                    "enabled": True,
                }
            ],
        }

        sources = get_tracking_sources(profile)

        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["platform"], "douyin")
        self.assertEqual(
            sources[0]["source_key"],
            tracking_source_key("douyin", "douyin-sec"),
        )

    def test_mixed_sources_normalize_tiktok_url_and_use_the_fixed_interval(self):
        profile = {
            "check_interval_minutes": 30,
            "tracking_sources": [
                {
                    "platform": "tiktok",
                    "profile_url": "https://www.tiktok.com/@jettvn",
                    "display_name": "Jett",
                    "check_interval_minutes": 5,
                },
                {
                    "platform": "douyin",
                    "sec_uid": "douyin-sec",
                    "check_interval_minutes": 10,
                },
            ],
        }

        sources = get_tracking_sources(profile)

        self.assertEqual([source["platform"] for source in sources], ["tiktok", "douyin"])
        self.assertEqual(sources[0]["unique_id"], "jettvn")
        # Per-source and per-profile intervals are ignored; every source uses 15 minutes.
        self.assertEqual(sources[0]["check_interval_minutes"], 15)
        self.assertEqual(sources[1]["check_interval_minutes"], 15)
        self.assertEqual(tracking_source_label(sources[0]), "Jett")

    def test_disabled_source_is_only_returned_when_requested(self):
        profile = {
            "tracking_sources": [
                {"platform": "tiktok", "unique_id": "disabled", "enabled": False}
            ]
        }

        self.assertEqual(get_tracking_sources(profile), [])
        self.assertEqual(len(get_tracking_sources(profile, include_disabled=True)), 1)

    def test_tiktok_username_accepts_profile_url_or_handle(self):
        self.assertEqual(normalize_tiktok_unique_id("@jettvn"), "jettvn")
        self.assertEqual(
            normalize_tiktok_unique_id("https://www.tiktok.com/@jettvn?lang=vi"),
            "jettvn",
        )


    def test_tracking_source_label_with_index_and_total(self):
        source_without_name = {
            "platform": "douyin",
            "sec_uid": "MS4wLjABAAAA1234567890",
        }
        source_with_name = {
            "platform": "douyin",
            "display_name": "Kênh thể hình",
            "sec_uid": "MS4wLjABAAAA1234567890",
        }
        self.assertEqual(
            tracking_source_label(source_without_name, index=1, total=10),
            "nguồn 1/10",
        )
        self.assertEqual(
            tracking_source_label(source_with_name, index=1, total=10),
            "nguồn 1/10 (Kênh thể hình)",
        )
        self.assertEqual(
            tracking_source_label(source_without_name, index=3),
            "nguồn 3",
        )
        self.assertEqual(
            tracking_source_label(source_without_name),
            "...1234567890",
        )
        self.assertEqual(
            tracking_source_label(source_with_name),
            "Kênh thể hình",
        )


if __name__ == "__main__":
    unittest.main()


class SocialSourceTests(unittest.TestCase):
    def sources(self, *rows):
        return get_tracking_sources({"tracking_sources": list(rows)}, include_disabled=True)

    def test_youtube_channels_from_links_handles_and_ids(self):
        from application.tracking.sources import serialize_tracking_sources

        rows = [
            {"platform": "youtube", "unique_id": "https://www.youtube.com/@MrBeast/shorts"},
            {"platform": "youtube", "profile_url": "youtube.com/channel/UCX6OQ3DkcsbYNE6H8uQQuVA"},
            {"platform": "youtube", "unique_id": "user/oldname"},
            {"platform": "youtube", "unique_id": "@mrbeast"},  # same channel, other case
        ]
        sources = self.sources(*rows)

        self.assertEqual([s["unique_id"] for s in sources], ["@MrBeast", "UCX6OQ3DkcsbYNE6H8uQQuVA", "user/oldname"])
        self.assertEqual(sources[0]["profile_url"], "https://www.youtube.com/@MrBeast")
        self.assertEqual(sources[1]["profile_url"], "https://www.youtube.com/channel/UCX6OQ3DkcsbYNE6H8uQQuVA")
        self.assertTrue(sources[0]["shorts_only"])
        saved = serialize_tracking_sources([{**rows[0], "shorts_only": False}])
        self.assertIs(saved[0]["shorts_only"], False)

    def test_facebook_pages_by_name_or_number(self):
        sources = self.sources(
            {"platform": "facebook", "profile_url": "https://www.facebook.com/MrBeast6000/reels/"},
            {"platform": "facebook", "unique_id": "https://www.facebook.com/profile.php?id=100089&sk=reels_tab"},
            {"platform": "facebook", "unique_id": "https://www.facebook.com/reel/123"},
        )

        self.assertEqual([s["unique_id"] for s in sources], ["MrBeast6000", "100089"])
        self.assertEqual(sources[1]["profile_url"], "https://www.facebook.com/profile.php?id=100089")

    def test_instagram_usernames(self):
        sources = self.sources(
            {"platform": "instagram", "unique_id": "https://www.instagram.com/natgeo/reels/"},
            {"platform": "instagram", "unique_id": "@NatGeo"},
            {"platform": "instagram", "unique_id": "https://www.instagram.com/reel/DhKqTTSPAg8/"},
        )

        self.assertEqual([s["unique_id"] for s in sources], ["natgeo"])
        self.assertEqual(tracking_source_label(sources[0]), "@natgeo")
        self.assertTrue(sources[0]["source_key"].startswith("instagram_"))

    def test_only_youtube_is_read_without_a_browser(self):
        from application.tracking.sources import source_needs_browser

        self.assertFalse(source_needs_browser("youtube"))
        for platform in ("douyin", "tiktok", "facebook", "instagram"):
            self.assertTrue(source_needs_browser(platform))

    def test_identity_ignores_case_except_douyin(self):
        from application.tracking.sources import source_identity

        self.assertEqual(source_identity({"platform": "youtube", "unique_id": "@MrBeast"}), "youtube:@mrbeast")
        self.assertEqual(source_identity({"platform": "douyin", "sec_uid": "MS4wAB"}), "douyin:MS4wAB")
