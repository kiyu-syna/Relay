import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import profile_automation.watchers.social_profile_monitor as social
from profile_automation.watchers.social_profile_monitor import (
    SocialProfileMonitor,
    SocialVideo,
    SourceUnavailable,
    parse_youtube_feed,
    reels_url,
)


FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/"
      xmlns="http://www.w3.org/2005/Atom">
 <yt:channelId>UCCpdDWkv61mzfWEZ0etGSAg</yt:channelId>
 <author><name>Kiên trì</name></author>
 <entry>
  <yt:videoId>older</yt:videoId>
  <title>Older long video</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=older"/>
  <published>2026-12-19T07:21:52+00:00</published>
  <media:group><media:description>links</media:description>
   <media:community><media:statistics views="12"/></media:community></media:group>
 </entry>
 <entry>
  <yt:videoId>newest</yt:videoId>
  <title>Muse Diff #ai</title>
  <link rel="alternate" href="https://www.youtube.com/shorts/newest"/>
  <published>2026-12-20T10:13:41+00:00</published>
  <media:group><media:description>promo https://x</media:description>
   <media:community><media:statistics views="7"/></media:community></media:group>
 </entry>
</feed>
"""


def _video(video_id: str, platform: str = "instagram", create_time: int = 0) -> SocialVideo:
    return SocialVideo(video_id, f"https://example/{video_id}", "", create_time, 0, 0, 0, "", "", platform=platform)


class SocialMonitorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def monitor(self, platform="instagram", unique_id="natgeo", **kwargs):
        return SocialProfileMonitor(
            profile_id="5",
            platform=platform,
            unique_id=unique_id,
            gemlogin_profile_id="5",
            state_dir=self.temp.name,
            source_key=f"{platform}_test",
            **kwargs,
        )

    def test_youtube_feed_is_read_newest_first_with_titles_as_captions(self):
        videos = parse_youtube_feed(FEED)

        self.assertEqual([video.aweme_id for video in videos], ["newest", "older"])
        self.assertEqual(videos[0].desc, "Muse Diff #ai")
        self.assertEqual(videos[0].share_url, "https://www.youtube.com/shorts/newest")
        self.assertEqual(videos[0].author_uid, "UCCpdDWkv61mzfWEZ0etGSAg")
        self.assertEqual(videos[0].play_count, 7)
        self.assertGreater(videos[0].create_time, videos[1].create_time)

    def test_youtube_keeps_only_shorts_unless_asked_for_long_videos(self):
        with patch.object(social, "_http_get", return_value=FEED):
            shorts = self.monitor("youtube", "UCCpdDWkv61mzfWEZ0etGSAg")._fetch_youtube()
            everything = self.monitor("youtube", "UCCpdDWkv61mzfWEZ0etGSAg", shorts_only=False)._fetch_youtube()

        self.assertEqual([video.aweme_id for video in shorts], ["newest"])
        self.assertEqual([video.aweme_id for video in everything], ["newest", "older"])

    def test_youtube_handle_is_resolved_once_and_kept_with_the_state(self):
        page = '<link rel="canonical" href="https://www.youtube.com/channel/UCCpdDWkv61mzfWEZ0etGSAg">'
        monitor = self.monitor("youtube", "@kientri4344")
        with patch.object(social, "_http_get", side_effect=[page, FEED, FEED]) as get:
            monitor.build_start_baseline()
            monitor.get_new_videos()

        self.assertEqual(get.call_count, 3)  # the channel page only the first time
        self.assertEqual(monitor.state.recall("channel_id"), "UCCpdDWkv61mzfWEZ0etGSAg")
        self.assertIn("channel_id", monitor.state.path.read_text(encoding="utf-8"))

    def test_youtube_falls_back_to_the_channel_tabs_when_the_feed_fails(self):
        monitor = self.monitor("youtube", "UCCpdDWkv61mzfWEZ0etGSAg")
        listing = {"channel_id": "UC", "channel": "Kiên trì", "entries": [{"id": "abc", "title": "Short"}]}
        with (
            patch.object(social, "_http_get", side_effect=OSError("feed down")),
            patch.object(social, "_yt_dlp_flat", return_value=listing) as flat,
        ):
            videos = monitor.fetch_latest_videos(details=False)

        flat.assert_called_once()
        self.assertEqual(videos[0].share_url, "https://www.youtube.com/shorts/abc")
        self.assertTrue(monitor.last_scan_succeeded)

    def test_first_scan_only_sets_the_baseline(self):
        monitor = self.monitor()
        with (
            patch.object(monitor, "_fetch_reels", return_value=[_video("a"), _video("b")]),
            patch.object(social, "video_details") as details,
        ):
            self.assertEqual(monitor.get_new_videos(), [])

        details.assert_not_called()
        self.assertEqual(monitor.state.seen_ids, {"a", "b"})

    def test_a_new_video_gets_its_real_details_and_is_returned_once(self):
        monitor = self.monitor()
        with patch.object(monitor, "_fetch_reels", return_value=[_video("a"), _video("b")]):
            monitor.build_start_baseline()
        info = {"timestamp": int(time.time()) + 10, "duration": 12.5, "description": "Real caption",
                "title": "Video by natgeo", "uploader": "National Geographic", "live_status": "not_live"}
        with (
            patch.object(monitor, "_fetch_reels", return_value=[_video("new"), _video("a"), _video("b")]),
            patch.object(social, "video_details", return_value=info) as details,
        ):
            new = monitor.get_new_videos()

        details.assert_called_once_with("https://example/new")
        self.assertEqual([video.aweme_id for video in new], ["new"])
        self.assertEqual(new[0].desc, "Real caption")
        self.assertEqual(new[0].duration_ms, 12500)
        self.assertTrue(new[0].detailed)
        monitor.mark_processed(new[0])
        with patch.object(monitor, "_fetch_reels", return_value=[_video("new"), _video("a")]):
            self.assertEqual(monitor.get_new_videos(), [])

    def test_an_old_video_showing_up_again_is_not_new(self):
        monitor = self.monitor()
        with patch.object(monitor, "_fetch_reels", return_value=[_video("a")]):
            monitor.build_start_baseline()
        old = {"timestamp": int(time.time()) - 30 * 86400, "live_status": "not_live"}
        with (
            patch.object(monitor, "_fetch_reels", return_value=[_video("old"), _video("a")]),
            patch.object(social, "video_details", return_value=old),
        ):
            self.assertEqual(monitor.get_new_videos(), [])

        self.assertIn("old", monitor.state.seen_ids)

    def test_live_and_upcoming_videos_wait_for_a_later_scan(self):
        monitor = self.monitor("youtube", "UCCpdDWkv61mzfWEZ0etGSAg")
        with patch.object(monitor, "_fetch_youtube", return_value=[_video("a", "youtube", 100)]):
            monitor.build_start_baseline()
        with (
            patch.object(monitor, "_fetch_youtube", return_value=[_video("live", "youtube", 200), _video("a", "youtube", 100)]),
            patch.object(social, "video_details", return_value={"live_status": "is_upcoming"}),
        ):
            self.assertEqual(monitor.get_new_videos(), [])

        self.assertNotIn("live", monitor.state.seen_ids)

    def test_only_a_few_new_videos_are_looked_up_per_scan(self):
        monitor = self.monitor()
        with patch.object(monitor, "_fetch_reels", return_value=[_video("old")]):
            monitor.build_start_baseline()
        fresh = [_video(str(index)) for index in range(5)]
        with (
            patch.object(monitor, "_fetch_reels", return_value=fresh),
            patch.object(social, "video_details", return_value={"timestamp": int(time.time()) + 5}) as details,
        ):
            monitor.get_new_videos()

        self.assertEqual(details.call_count, social.MAX_DETAIL_LOOKUPS)

    def test_reels_page_skips_pinned_reels_and_hidden_duplicates(self):
        page = Mock(url="https://www.instagram.com/natgeo/reels/")
        page.evaluate.return_value = [
            {"id": "pinned", "pinned": True},
            {"id": "r1", "pinned": False},
            {"id": "r1", "pinned": False},
            {"id": "r2", "pinned": False},
        ]
        videos = self.monitor()._scan_reels_page(page)

        page.goto.assert_called_once()
        self.assertEqual(page.goto.call_args.args[0], "https://www.instagram.com/natgeo/reels/")
        self.assertEqual([video.aweme_id for video in videos], ["r1", "r2"])
        self.assertEqual(videos[0].share_url, "https://www.instagram.com/reel/r1/")

    def test_a_login_wall_is_reported_instead_of_an_empty_scan(self):
        page = Mock(url="https://www.instagram.com/accounts/login/?next=/natgeo/reels/")
        page.wait_for_selector.side_effect = TimeoutError("no reels")
        with self.assertRaisesRegex(SourceUnavailable, "đăng nhập"):
            self.monitor()._scan_reels_page(page)

    def test_facebook_reels_tab_addresses(self):
        self.assertEqual(reels_url("facebook", "MrBeast6000"), "https://www.facebook.com/MrBeast6000/reels/")
        self.assertEqual(
            reels_url("facebook", "100089"),
            "https://www.facebook.com/profile.php?id=100089&sk=reels_tab",
        )

    def test_the_state_file_is_not_written_before_the_baseline(self):
        monitor = self.monitor("youtube", "@someone")
        monitor.state.remember("channel_id", "UC")
        self.assertFalse(Path(monitor.state.path).exists())


if __name__ == "__main__":
    unittest.main()
