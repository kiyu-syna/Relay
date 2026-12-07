import tempfile
import unittest
from pathlib import Path

from application.discovery.service import DiscoveryService

ROW = {"aweme_id": "111", "desc": "a", "rate": 1, "is_new": True, "download_urls": ["https://x"]}


class KeptVideoTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.broken = False

    def make(self):
        def download(item, destination, on_progress=None):
            if self.broken:
                raise RuntimeError("no")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"video")
            return destination

        return DiscoveryService(directory=self.folder, used_ids=set, downloader=download)

    def test_kept_video_stays_after_a_new_scan_and_a_restart(self):
        service = self.make()
        service.videos = [dict(ROW)]
        self.broken = True
        service.keep("111", background=False)
        self.assertEqual(service.snapshot()["saved"][0]["save_state"], "failed")
        self.broken = False
        service.keep("111", background=False)
        service.videos = []
        again = self.make()
        again.videos = []
        kept = again.snapshot()["saved"][0]
        self.assertEqual(kept["save_state"], "done")
        self.assertNotIn("download_urls", kept)
        self.assertTrue(Path(again.items_for(["111"], 5)[0]["local_path"]).is_file())
        again.forget("111")
        self.assertEqual(again.snapshot()["saved"], [])
        self.assertFalse((self.folder / "saved" / "111.mp4").exists())

    def test_a_video_from_the_browser_is_kept_with_what_the_page_said(self):
        service = self.make()
        service.translator = lambda texts: {text: f"vi {text}" for text in texts}
        video = {"video_id": "222", "description": "原文", "author_nickname": "kênh", "duration_ms": 9000,
                 "like_count": 5, "download_url": "https://a", "download_urls": ["https://a", "https://b"]}
        service.keep_from_browser(video, background=False)
        # Clicking again does not add it twice.
        service.keep_from_browser(video, background=False)
        kept, = service.snapshot()["saved"]
        self.assertEqual((kept["author"], kept["desc_vi"], kept["likes"], kept["duration_s"], kept["save_state"]),
                         ("kênh", "vi 原文", 5, 9, "done"))
        self.assertEqual(service.items_for(["222"], 5)[0]["download_urls"], ["https://a", "https://b"])
        with self.assertRaises(ValueError):
            service.keep_from_browser({"video_id": "333"}, background=False)


if __name__ == "__main__":
    unittest.main()
