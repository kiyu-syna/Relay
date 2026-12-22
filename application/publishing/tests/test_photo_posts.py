import base64
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from application.publishing.extension_upload_service import ExtensionUploadRequest, ExtensionUploadService
from application.publishing.manual_publish_service import (
    ManualPublishItem,
    ManualPublishRequest,
    ManualPublishService,
    ManualPublishTarget,
)
from application.publishing.post_removal_service import PostRemovalService
from application.workflows.video_job_store import VideoJobStore
from profile_automation.uploaders import photo_post, post_removal
from profile_automation.watchers.douyin_video import DouyinVideo


class LivePageWordingTests(unittest.TestCase):
    """What the real Facebook pages showed on 2026-12-22."""

    def test_the_link_is_built_when_facebook_only_returns_ids(self):
        story_id = base64.b64encode(b"S:_I12148:99001").decode()
        answer = {"data": {"story_create": {"story_id": story_id, "post_id": "99001", "story": None}}}
        self.assertEqual(photo_post.facebook_story_url(json.dumps(answer)),
                         "https://www.facebook.com/12148/posts/99001")
        answer["data"]["story_create"]["post_id"] = "5"
        self.assertEqual(photo_post.facebook_story_url(json.dumps(answer)), "")

    def test_the_post_menu_and_the_gone_page_are_recognised(self):
        self.assertTrue(post_removal.FB_MENU_RE.match("Hành động đối với bài viết này của Jett - Valorant"))
        self.assertIsNone(post_removal.FB_MENU_RE.match("Bình luận về bài viết của Jett - Valorant"))
        self.assertTrue(post_removal.FB_GONE_RE.search("Bạn hiện không xem được nội dung này"))


class PhotoHelperTests(unittest.TestCase):
    def test_only_real_jpg_and_png_files_are_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            good = Path(folder, "a.JPG")
            good.write_bytes(b"x")
            bad = Path(folder, "a.gif")
            bad.write_bytes(b"x")
            self.assertEqual(photo_post.validate_photos([str(good)]), [good.resolve()])
            for paths in ([], [str(bad)], [str(good)] * 11):
                with self.assertRaises(ValueError):
                    photo_post.validate_photos(paths)
            with self.assertRaises(FileNotFoundError):
                photo_post.validate_photos([str(Path(folder, "missing.png"))])

    def test_reads_the_new_post_address_from_facebooks_answer(self):
        body = "\n".join([
            "for (;;);" + json.dumps({"data": {"story_create": {"story": {"url": "https://www.facebook.com/me/posts/pfbid1"}}}}),
            "not json",
        ])
        self.assertEqual(photo_post.facebook_story_url(body), "https://www.facebook.com/me/posts/pfbid1")
        self.assertEqual(photo_post.facebook_story_url('{"data": {}}'), "")

    def test_a_post_key_only_comes_from_that_platforms_own_post_address(self):
        key = post_removal.post_key
        self.assertEqual(key("facebook", "https://www.facebook.com/reel/123"), "123")
        self.assertEqual(key("facebook", "https://www.facebook.com/me/posts/pfbidAb1"), "pfbidAb1")
        self.assertEqual(key("facebook", "https://www.facebook.com/photo.php?fbid=55"), "55")
        self.assertEqual(key("instagram", "https://www.instagram.com/p/Ab_c-1/"), "Ab_c-1")
        for platform, url in (("facebook", "https://evil.test/reel/1"), ("facebook", "https://www.facebook.com/me"),
                              ("instagram", "https://www.instagram.com/someone/"), ("x", "https://x.com/a/status/1")):
            self.assertEqual(key(platform, url), "")


class _Profiles:
    def load(self, profile_id):
        return {"id": profile_id, "facebook": {"enabled": True}, "instagram": {"enabled": True}}


class PostRemovalServiceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.jobs = VideoJobStore(str(Path(folder.name, "jobs.json")))
        profile = _Profiles().load("1")
        self.jobs.ensure_job("1", DouyinVideo("v1", "", "", 0, 0, 0, 0, "", ""), profile)
        self.jobs.set_platform_status("1", "v1", "facebook", "success", post_url="https://www.facebook.com/reel/9")

    def _wait(self):
        for _ in range(200):
            state = self.jobs.get_job("1", "v1")["platforms"]["facebook"]
            if state.get("removal") != "removing":
                return state
            time.sleep(0.01)
        self.fail("removal did not finish")

    def test_a_confirmed_delete_is_recorded_and_stays_a_success(self):
        calls = []
        service = PostRemovalService(_Profiles(), self.jobs, runner=lambda *args: calls.append(args))
        service.start("1", "v1", "facebook")
        state = self._wait()
        self.assertEqual((state["removal"], state["status"]), ("removed", "success"))
        self.assertTrue(state["removed_at"])
        self.assertEqual(calls[0][3], "https://www.facebook.com/reel/9")
        with self.assertRaises(ValueError):
            service.start("1", "v1", "facebook")

    def test_a_failed_delete_keeps_the_reason(self):
        def boom(*_args):
            raise RuntimeError("Không tìm thấy nút ba chấm của bài.")

        PostRemovalService(_Profiles(), self.jobs, runner=boom).start("1", "v1", "facebook")
        state = self._wait()
        self.assertEqual(state["removal"], "failed")
        self.assertIn("ba chấm", state["removal_error"])

    def test_refuses_without_a_link_or_for_other_platforms(self):
        service = PostRemovalService(_Profiles(), self.jobs, runner=lambda *args: None)
        for platform in ("instagram", "tiktok"):
            with self.assertRaises(ValueError):
                service.start("1", "v1", platform)

    def test_an_interrupted_delete_is_not_left_spinning(self):
        self.jobs.set_platform_removal("1", "v1", "facebook", "removing")
        PostRemovalService(_Profiles(), self.jobs).recover()
        self.assertEqual(self.jobs.get_job("1", "v1")["platforms"]["facebook"]["removal"], "failed")


class PhotoSubmitTests(unittest.TestCase):
    def test_a_photo_post_only_goes_to_the_platforms_that_take_photos(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder, "a.png")
            image.write_bytes(b"x")
            ingest = ExtensionUploadService(jobs=VideoJobStore(str(Path(folder, "jobs.json"))))
            service = ManualPublishService(ingest, ready_check=object())
            rows = [{"id": "1", "available": True, "platforms": {"tiktok": True, "facebook": True}}]
            item = ManualPublishItem(file_path=str(image), caption="c", image_paths=(str(image),))
            with patch.object(service, "list_profiles", return_value=rows), \
                    patch.object(ingest, "submit", return_value={"accepted": True, "job": {}}) as submit:
                with self.assertRaisesRegex(ValueError, "Facebook, Instagram và Threads"):
                    service.submit(ManualPublishRequest(items=(item,), targets=(ManualPublishTarget("1", ("tiktok",)),)))
                submit.assert_not_called()
                service.submit(ManualPublishRequest(
                    items=(item,), targets=(ManualPublishTarget("1", ("tiktok", "facebook")),)
                ))
                self.assertEqual(submit.call_args.args[0].platforms, ("facebook",))

    def test_every_picture_is_copied_in_order(self):
        with tempfile.TemporaryDirectory() as folder:
            sources = []
            for number in (1, 2):
                path = Path(folder, f"s{number}.jpg")
                path.write_bytes(b"x" * number)
                sources.append(str(path))
            jobs = VideoJobStore(str(Path(folder, "jobs.json")))
            service = ExtensionUploadService(jobs=jobs, profiles=_Profiles())
            service.profiles.normalize_profile_id = str
            managed = str(Path(folder, "managed", "1_v1.mp4"))
            with patch("application.publishing.extension_upload_service.get_tracking_download_path",
                       return_value=managed):
                service.submit(ExtensionUploadRequest(
                    profile_id="1", video_id="v1", file_path=sources[0], image_paths=tuple(sources),
                    platforms=("facebook",), description="c", use_supplied_caption=True,
                    source_key="dyna_local_publish", hold=True,
                ))
            job = jobs.get_job("1", "v1")
            self.assertEqual([Path(item).stat().st_size for item in job["image_paths"]], [1, 2])
            self.assertEqual(job["download_path"], job["image_paths"][0])
            self.assertEqual(job["status"], "unscheduled")


if __name__ == "__main__":
    unittest.main()
