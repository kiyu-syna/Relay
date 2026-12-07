import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from profile_automation.uploaders import tiktok_uploader


class TikTokUploaderLoggingTests(unittest.TestCase):
    def test_confirmation_signal_accepts_visible_success_text(self):
        page = Mock()

        def get_by_text(text, exact=False):
            locator = Mock()
            locator.first.is_visible.return_value = text == "Manage posts"
            return locator

        page.get_by_text.side_effect = get_by_text
        page.url = tiktok_uploader.UPLOAD_URL

        signal = tiktok_uploader._publish_confirmation_signal(page)

        self.assertEqual(signal, 'text="Manage posts"')

    def test_upload_progress_label_is_not_a_publish_confirmation(self):
        page = Mock()

        def get_by_text(text, exact=False):
            locator = Mock()
            # TikTok Studio shows "Uploaded" next to the file before Post is clicked.
            locator.first.is_visible.return_value = text == "Uploaded"
            return locator

        page.get_by_text.side_effect = get_by_text
        page.url = tiktok_uploader.UPLOAD_URL
        page.locator.side_effect = RuntimeError("no toast")

        self.assertEqual(tiktok_uploader._publish_confirmation_signal(page), "")

    def test_text_already_visible_before_posting_is_ignored(self):
        page = Mock()

        def get_by_text(text, exact=False):
            locator = Mock()
            locator.first.is_visible.return_value = text == "Manage posts"
            return locator

        page.get_by_text.side_effect = get_by_text
        page.url = tiktok_uploader.UPLOAD_URL
        page.locator.side_effect = RuntimeError("no toast")

        already_visible = tiktok_uploader._visible_confirmation_texts(page)
        signal = tiktok_uploader._publish_confirmation_signal(page, already_visible)

        self.assertEqual(already_visible, frozenset({"Manage posts"}))
        self.assertEqual(signal, "")

    def test_confirmation_signal_accepts_content_page_url(self):
        page = Mock()
        page.get_by_text.side_effect = RuntimeError("not visible")
        page.url = "https://www.tiktok.com/tiktokstudio/content"

        signal = tiktok_uploader._publish_confirmation_signal(page)

        self.assertEqual(signal, 'url="https://www.tiktok.com/tiktokstudio/content"')

    def test_confirmation_wait_polls_until_signal_appears(self):
        page = Mock()
        with (
            patch.object(
                tiktok_uploader,
                "_publish_confirmation_signal",
                side_effect=["", 'text="Video uploaded"'],
            ) as confirmation,
            patch.object(tiktok_uploader.time, "monotonic", side_effect=[10, 10]),
            patch.object(tiktok_uploader.time, "sleep") as sleep,
        ):
            signal = tiktok_uploader._wait_for_publish_confirmation(
                page,
                timeout_seconds=45,
            )

        self.assertEqual(signal, 'text="Video uploaded"')
        self.assertEqual(confirmation.call_count, 2)
        sleep.assert_called_once_with(2)

    def _post_page(self, url=None, button_enabled=True, button_visible=True):
        page = Mock()
        page.url = url or tiktok_uploader.UPLOAD_URL
        button = Mock()
        button.is_visible.return_value = button_visible
        button.is_enabled.return_value = button_enabled
        return page, button

    def test_a_post_click_that_changed_nothing_is_clicked_once_more(self):
        page, button = self._post_page()
        progress = Mock()
        with patch.object(
            tiktok_uploader,
            "_wait_for_publish_confirmation",
            side_effect=["", 'url="https://www.tiktok.com/tiktokstudio/content"'],
        ), patch.object(tiktok_uploader, "_publish_confirmation_signal", return_value=""):
            confirmation = tiktok_uploader._click_post_and_confirm(
                page, button, ignore=frozenset(), is_safe=True, progress=progress
            )

        self.assertIn("tiktokstudio/content", confirmation)
        self.assertEqual(button.click.call_count, 2)

    def test_a_slow_post_is_not_clicked_twice(self):
        for kwargs in ({"button_enabled": False}, {"button_visible": False}, {"url": "https://www.tiktok.com/tiktokstudio/content"}):
            page, button = self._post_page(**kwargs)
            with patch.object(
                tiktok_uploader, "_wait_for_publish_confirmation", side_effect=["", ""]
            ), patch.object(tiktok_uploader, "_publish_confirmation_signal", return_value=""):
                confirmation = tiktok_uploader._click_post_and_confirm(
                    page, button, ignore=frozenset(), is_safe=True, progress=Mock()
                )

            self.assertEqual(confirmation, "")
            self.assertEqual(button.click.call_count, 1, kwargs)

    def test_a_confirmed_post_is_clicked_once(self):
        page, button = self._post_page()
        with patch.object(
            tiktok_uploader, "_wait_for_publish_confirmation", return_value='text="Manage posts"'
        ):
            confirmation = tiktok_uploader._click_post_and_confirm(
                page, button, ignore=frozenset(), is_safe=True, progress=Mock()
            )

        self.assertEqual(confirmation, 'text="Manage posts"')
        self.assertEqual(button.click.call_count, 1)

    def test_a_confirmation_that_appears_after_the_first_wait_prevents_the_second_click(self):
        page, button = self._post_page()
        with patch.object(
            tiktok_uploader, "_wait_for_publish_confirmation", side_effect=["", 'text="Manage posts"']
        ), patch.object(tiktok_uploader, "_publish_confirmation_signal", return_value='text="Manage posts"'):
            confirmation = tiktok_uploader._click_post_and_confirm(
                page, button, ignore=frozenset(), is_safe=True, progress=Mock()
            )

        self.assertEqual(confirmation, 'text="Manage posts"')
        self.assertEqual(button.click.call_count, 1)

    def test_post_click_failure_is_not_reported_as_success(self):
        with tempfile.TemporaryDirectory() as directory:
            video_path = Path(directory) / "video.mp4"
            video_path.write_bytes(b"video")
            video = SimpleNamespace(aweme_id="video-1", desc="caption")
            profile = {
                # Not a real profile id: the test must never read a real TikTok cooldown.
                "id": "tiktok-test",
                "tiktok": {"gemlogin_profile_id": "tiktok-test", "enabled": True},
                "browser": {"provider": "local_chromium"},
            }
            context = Mock()
            browser = Mock(contexts=[context])
            page = Mock()
            page.url = tiktok_uploader.UPLOAD_URL
            page.is_closed.return_value = False
            caption_box = Mock()
            page.wait_for_selector.return_value = caption_box
            content_check = Mock()
            content_check.first.is_visible.return_value = True
            page.get_by_text.return_value.or_.return_value = content_check
            post_button = Mock()
            post_button.is_enabled.return_value = True
            post_button.click.side_effect = RuntimeError("post click failed")
            page.locator.return_value.last = post_button

            with (
                patch.object(
                    tiktok_uploader,
                    "connected_gemlogin_profile",
                    return_value=nullcontext(browser),
                ),
                patch.object(tiktok_uploader, "create_background_page", return_value=page),
                patch.object(tiktok_uploader, "attach_response_trace", return_value={}),
                patch.object(tiktok_uploader, "is_captcha_present", return_value=False),
                patch.object(tiktok_uploader, "set_video_file_background"),
                patch.object(tiktok_uploader, "_type_caption_with_tiktok_hashtags"),
                patch.object(tiktok_uploader, "record_browser_diagnostic"),
                patch.object(tiktok_uploader, "browser_profile_label", return_value="Chrome 3"),
                patch.object(tiktok_uploader.time, "sleep"),
            ):
                result = tiktok_uploader.TikTokUploader().upload(
                    str(video_path),
                    video,
                    profile,
                )

        self.assertFalse(result)


if __name__ == "__main__":
    unittest.main()


class TikTokPostButtonTests(unittest.TestCase):
    def test_prefers_tiktoks_own_post_button_test_id(self):
        page = Mock()
        by_id = page.locator.return_value
        by_id.count.return_value = 1

        button = tiktok_uploader._find_post_button(page)

        self.assertIs(button, by_id.last)
        page.locator.assert_called_once_with('button[data-e2e="post_video_button"]')
        page.get_by_role.assert_not_called()

    def test_uses_a_button_named_exactly_post_when_the_test_id_is_missing(self):
        page = Mock()
        page.locator.return_value.count.return_value = 0
        exact = page.get_by_role.return_value
        exact.count.return_value = 2

        button = tiktok_uploader._find_post_button(page)

        self.assertIs(button, exact.last)

    def test_falls_back_to_the_broad_match_when_no_exact_button(self):
        page = Mock()
        page.locator.return_value.count.return_value = 0
        page.get_by_role.return_value.count.return_value = 0

        button = tiktok_uploader._find_post_button(page)

        self.assertIs(button, page.locator.return_value.last)

    def test_exit_prompt_is_cancelled_to_keep_the_draft(self):
        page = Mock()
        dialog = page.locator.return_value.first
        dialog.is_visible.return_value = True
        cancel = dialog.get_by_role.return_value
        cancel.count.return_value = 1
        cancel.first.is_visible.return_value = True

        self.assertTrue(tiktok_uploader._cancel_exit_prompt(page))
        cancel.first.click.assert_called_once()

    def test_no_exit_prompt_means_nothing_is_clicked(self):
        page = Mock()
        page.locator.return_value.first.is_visible.return_value = False

        self.assertFalse(tiktok_uploader._cancel_exit_prompt(page))

    def test_a_covered_post_button_falls_back_to_a_forced_click(self):
        page = Mock()
        page.url = tiktok_uploader.UPLOAD_URL
        button = Mock()
        button.click.side_effect = [RuntimeError("element intercepts pointer events"), None]
        with patch.object(
            tiktok_uploader, "_wait_for_publish_confirmation", return_value='text="Manage posts"'
        ):
            tiktok_uploader._click_post_and_confirm(
                page, button, ignore=frozenset(), is_safe=True, progress=Mock()
            )

        self.assertEqual(button.click.call_args_list[1].kwargs, {"force": True})


class TikTokPostButtonNameTests(unittest.TestCase):
    def test_only_the_post_button_matches_not_the_posts_menu_or_neighbours(self):
        matches = tiktok_uploader.POST_BUTTON_NAME.match

        for name in ("Post", "Đăng", " Đăng "):
            self.assertTrue(matches(name), name)
        # The side menu item "Posts"/"Bài đăng" and the buttons beside Post must not match.
        for name in ("Posts", "Bài đăng", "Hủy bỏ", "Discard", "Save draft", "Post now", "Thời điểm đăng"):
            self.assertFalse(matches(name), name)


class TikTokPostRequestWatchTests(unittest.TestCase):
    def test_finds_ids_in_nested_responses(self):
        found = tiktok_uploader._find_post_ids({"data": {"item": {"item_id": "7731234567890123456", "n": 1}}, "id": "12"})

        self.assertEqual(found, ["item_id=7731234567890123456"])

    def test_records_xhr_calls_and_post_ids(self):
        page = Mock()
        seen = tiktok_uploader.watch_post_requests(page)
        capture = page.on.call_args.args[1]
        response = Mock()
        response.url = "https://www.tiktok.com/tiktok/web/project/post/v1/?x=1"
        response.status = 200
        response.request.resource_type = "xhr"
        response.request.method = "POST"
        response.headers = {"content-type": "application/json"}
        response.json.return_value = {"item_id": "7731234567890123456"}

        capture(response)

        self.assertEqual(len(seen), 1)
        self.assertIn("POST www.tiktok.com/tiktok/web/project/post/v1/ 200", seen[0])
        self.assertIn("item_id=7731234567890123456", seen[0])

    def test_ignores_static_resources_and_survives_odd_responses(self):
        page = Mock()
        seen = tiktok_uploader.watch_post_requests(page)
        capture = page.on.call_args.args[1]
        image = Mock()
        image.request.resource_type = "image"
        broken = Mock()
        broken.request.resource_type = "xhr"
        broken.request.method = "POST"
        broken.url = "https://x.test/a"
        broken.headers = {"content-type": "application/json"}
        broken.json.side_effect = ValueError("not json")

        capture(image)
        capture(broken)

        self.assertEqual(seen, [])


class TikTokPostUrlTests(unittest.TestCase):
    def test_takes_the_id_from_the_call_that_created_the_post(self):
        from profile_automation.uploaders.tiktok_uploader import tiktok_post_url

        requests = [
            "POST www.tiktok.com/tiktok/web/project/post/v1/ 200 ids[item_id=7716499139118320903]",
            # The list of posts names older videos.
            "POST www.tiktok.com/tiktok/creator/manage/item_list/v1/ 200 ids[item_id=7666701261923749138]",
        ]

        self.assertEqual(tiktok_post_url(requests), "https://www.tiktok.com/@/video/7716499139118320903")

    def test_no_link_when_that_call_was_not_seen(self):
        from profile_automation.uploaders.tiktok_uploader import tiktok_post_url

        requests = ["POST www.tiktok.com/tiktok/creator/manage/item_list/v1/ 200 ids[item_id=7666701261923749138]"]

        self.assertEqual(tiktok_post_url(requests), "")
