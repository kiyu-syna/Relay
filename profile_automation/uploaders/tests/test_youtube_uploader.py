import unittest
from unittest.mock import Mock, patch

from profile_automation.uploaders.youtube_uploader import (
    YOUTUBE_CHECK_COMPLETE,
    YOUTUBE_CHECK_COPYRIGHT,
    YOUTUBE_CHECK_PENDING,
    _classify_youtube_check_status,
    _record_page_error_before_close,
    _select_public_visibility,
    _wait_for_youtube_publish_confirmation,
    _youtube_file_chooser,
    _youtube_publish_confirmation_signal,
    _youtube_upload_textbox,
)


class YouTubeUploaderTests(unittest.TestCase):
    def test_copyright_claim_is_classified_for_cancellation(self):
        result = _classify_youtube_check_status(
            ["Đã kiểm tra xong. Phát hiện nội dung được xác nhận quyền sở hữu."]
        )

        self.assertEqual(result, YOUTUBE_CHECK_COPYRIGHT)

    def test_completed_check_without_copyright_can_continue(self):
        result = _classify_youtube_check_status(
            ["Đã kiểm tra xong. Không phát hiện vấn đề nào."]
        )

        self.assertEqual(result, YOUTUBE_CHECK_COMPLETE)

    def test_upload_progress_is_not_mistaken_for_completed_check(self):
        result = _classify_youtube_check_status(["Đang kiểm tra 5% ... Còn 10 phút"])

        self.assertEqual(result, YOUTUBE_CHECK_PENDING)

    @staticmethod
    def _studio(radio_visible: bool):
        radios = Mock()
        radios.count.return_value = 1
        radios.nth.return_value.is_visible.return_value = radio_visible
        page = Mock()
        page.is_closed.return_value = False
        page.locator.return_value = radios
        return page

    def test_not_published_while_the_visibility_step_is_still_open(self):
        page = self._studio(radio_visible=True)
        # Words like this sit on the page before the button is pressed.
        page.get_by_text.return_value.count.return_value = 1

        self.assertEqual(_youtube_publish_confirmation_signal(page), "")

    def test_published_once_the_visibility_step_is_gone(self):
        self.assertEqual(
            _youtube_publish_confirmation_signal(self._studio(radio_visible=False)),
            "visibility_step_closed",
        )

    def test_a_closed_tab_is_not_a_confirmation(self):
        page = self._studio(radio_visible=False)
        page.is_closed.return_value = True

        self.assertEqual(_youtube_publish_confirmation_signal(page), "")

    def test_publish_confirmation_wait_polls_until_signal_appears(self):
        page = Mock()
        with (
            patch(
                "profile_automation.uploaders.youtube_uploader._youtube_publish_confirmation_signal",
                side_effect=["", "visibility_step_closed"],
            ) as confirmation,
            patch(
                "profile_automation.uploaders.youtube_uploader.time.monotonic",
                side_effect=[10, 10],
            ),
            patch("profile_automation.uploaders.youtube_uploader.pump_sleep") as sleep,
        ):
            signal = _wait_for_youtube_publish_confirmation(page)

        self.assertEqual(signal, "visibility_step_closed")
        self.assertEqual(confirmation.call_count, 2)
        sleep.assert_called_once_with(2)

    def test_upload_textbox_targets_the_visible_enabled_editor(self):
        page = Mock()
        matches = Mock()
        expected = Mock()
        matches.first = expected
        page.locator.return_value = matches

        result = _youtube_upload_textbox(page, required=True)

        self.assertIs(result, expected)
        page.locator.assert_called_once_with(
            'div#textbox[role="textbox"][contenteditable="true"]'
            '[aria-required="true"][aria-disabled="false"]:visible'
        )

    def test_file_chooser_is_scoped_to_an_enabled_upload_button(self):
        page = Mock()
        matches = Mock()
        expected = Mock()
        matches.first = expected
        page.locator.return_value = matches

        result = _youtube_file_chooser(page)

        self.assertIs(result, expected)
        page.locator.assert_called_once_with(
            'button[aria-label="Chọn tệp"][aria-disabled="false"], '
            'button[aria-label="Select files"][aria-disabled="false"]'
        )

    @patch("profile_automation.uploaders.youtube_uploader.record_browser_diagnostic")
    def test_page_error_is_recorded_before_cleanup(self, record):
        state = {"recorded": False}
        page = Mock()

        with self.assertRaisesRegex(RuntimeError, "textbox timeout"):
            with _record_page_error_before_close(
                page,
                profile_id="3",
                video_id="video-1",
                url="https://studio.youtube.com/upload",
                last_response={"status": 200},
                state=state,
            ):
                raise RuntimeError("textbox timeout")

        self.assertTrue(state["recorded"])
        self.assertIs(record.call_args.kwargs["page"], page)
        self.assertEqual(str(record.call_args.kwargs["error"]), "textbox timeout")

    @staticmethod
    def _public_radio(initially_checked: bool):
        state = {"checked": initially_checked}
        container = Mock()
        container.click.side_effect = lambda **_kwargs: state.update(checked=True)
        radio = Mock()
        radio.is_visible.return_value = True
        radio.get_attribute.side_effect = (
            lambda name: "true" if name == "aria-checked" and state["checked"] else "false"
        )
        radio.locator.return_value = container
        radios = Mock()
        radios.count.return_value = 1
        radios.nth.return_value = radio
        return radio, container, radios

    def test_selects_exact_public_radio_and_confirms_checked_state(self):
        page = Mock()
        radio, container, radios = self._public_radio(initially_checked=False)
        page.locator.return_value = radios

        _select_public_visibility(page, timeout_seconds=1)

        page.locator.assert_called_once_with(
            'tp-yt-paper-radio-button[name="PUBLIC"][aria-disabled="false"]'
        )
        radio.locator.assert_called_once_with("#radioContainer")
        container.click.assert_called_once_with(force=True)

    def test_already_public_does_not_click_again(self):
        page = Mock()
        _radio, container, radios = self._public_radio(initially_checked=True)
        page.locator.return_value = radios

        _select_public_visibility(page, timeout_seconds=1)

        container.click.assert_not_called()


class WaitForChecksTests(unittest.TestCase):
    """Studio leaves the closed dialog in the DOM, so only visible progress labels count."""

    @staticmethod
    def _page(label_texts, form_visible: bool):
        texts = iter(label_texts)
        labels = Mock()
        labels.all_inner_texts.side_effect = lambda: next(texts, [])
        form = Mock()
        form.is_visible.return_value = form_visible
        page = Mock()
        page.get_by_text.return_value.count.return_value = 0

        def locator(selector):
            if "progress-label" in selector:
                return labels
            holder = Mock()
            holder.first = form
            return holder

        page.locator.side_effect = locator
        return page

    def _wait(self, page):
        from profile_automation.uploaders import youtube_uploader as module

        clock = {"now": 0.0}

        def sleep(seconds):
            clock["now"] += seconds

        with (
            patch.object(module.time, "monotonic", side_effect=lambda: clock["now"]),
            patch.object(module, "pump_sleep", side_effect=sleep),
        ):
            result = module._wait_for_youtube_checks_complete(page, "3", "video-1", timeout_seconds=900)
        return result, clock["now"]

    def test_stops_quickly_when_the_upload_dialog_closes(self):
        from profile_automation.uploaders.youtube_uploader import YOUTUBE_CHECK_DIALOG_CLOSED

        page = self._page(
            [["Đã hoàn tất quá trình tải lên ... Quá trình xử lý sẽ sớm bắt đầu"]],
            form_visible=False,
        )

        result, elapsed = self._wait(page)

        self.assertEqual(result, YOUTUBE_CHECK_DIALOG_CLOSED)
        self.assertLess(elapsed, 60)

    def test_keeps_waiting_while_the_form_is_open_without_a_label(self):
        page = self._page([[], [], [], [], [], [], [], [], [], [], [], [], [], [], [], [], [], [],
                           ["Đã kiểm tra xong. Không phát hiện vấn đề nào."]], form_visible=True)

        result, _elapsed = self._wait(page)

        self.assertEqual(result, YOUTUBE_CHECK_COMPLETE)

    def test_only_visible_progress_labels_are_read(self):
        from profile_automation.uploaders import youtube_uploader as module

        self.assertTrue(module.YOUTUBE_PROGRESS_LABEL_SELECTOR.endswith(":visible"))


if __name__ == "__main__":
    unittest.main()


class AdvanceToVisibilityStepTests(unittest.TestCase):
    def _page(self, visible_after_clicks: int):
        state = {"clicks": 0}

        radio = unittest.mock.MagicMock()
        radio.count.return_value = 1
        radio.nth.return_value.is_visible.side_effect = lambda: state["clicks"] >= visible_after_clicks

        next_button = unittest.mock.MagicMock()
        next_button.evaluate.side_effect = lambda *_: state.__setitem__("clicks", state["clicks"] + 1)

        page = unittest.mock.MagicMock()

        def locator(selector):
            holder = unittest.mock.MagicMock()
            if "PUBLIC" in selector:
                return radio
            holder.first = next_button
            return holder

        page.locator.side_effect = locator
        page.frames = []
        return page, state

    def test_keeps_pressing_next_until_visibility_step_shows(self):
        from profile_automation.uploaders import youtube_uploader as module

        page, state = self._page(visible_after_clicks=4)
        with unittest.mock.patch.object(module, "pump_sleep"):
            module._advance_to_visibility_step(page)

        self.assertEqual(state["clicks"], 4)

    def test_stops_immediately_when_already_on_visibility_step(self):
        from profile_automation.uploaders import youtube_uploader as module

        page, state = self._page(visible_after_clicks=0)
        with unittest.mock.patch.object(module, "pump_sleep"):
            module._advance_to_visibility_step(page)

        self.assertEqual(state["clicks"], 0)


class YouTubePostUrlTests(unittest.TestCase):
    def test_picks_the_video_link_and_ignores_studio_and_channel_links(self):
        from profile_automation.uploaders.youtube_uploader import youtube_video_url_from_links

        hrefs = [
            "https://studio.youtube.com/video/Vz3cF95eZSY/edit",
            "https://www.youtube.com/channel/UCpu483Og4GIbxbTFgdJTCEA",
            "https://youtube.com/shorts/Vz3cF95eZSY",
        ]

        self.assertEqual(youtube_video_url_from_links(hrefs), "https://youtube.com/shorts/Vz3cF95eZSY")

    def test_normalises_watch_and_short_links_to_a_shorts_url(self):
        from profile_automation.uploaders.youtube_uploader import youtube_video_url_from_links

        self.assertEqual(
            youtube_video_url_from_links(["https://www.youtube.com/watch?v=abcdefghijk&t=3"]),
            "https://youtube.com/shorts/abcdefghijk",
        )
        self.assertEqual(
            youtube_video_url_from_links(["https://youtu.be/abcdefghijk"]),
            "https://youtube.com/shorts/abcdefghijk",
        )

    def test_returns_empty_when_there_is_no_video_link(self):
        from profile_automation.uploaders.youtube_uploader import youtube_video_url_from_links

        self.assertEqual(youtube_video_url_from_links(["https://www.youtube.com/", "", None]), "")

    def test_remember_keeps_the_first_link_and_never_raises(self):
        from profile_automation.uploaders import youtube_uploader as module
        from profile_automation.uploaders.base_uploader import POST_URL_KEY

        page = Mock()
        page.evaluate.return_value = ["https://youtube.com/shorts/abcdefghijk"]
        profile = {}
        module._remember_youtube_post_url(page, profile, Mock())
        page.evaluate.side_effect = RuntimeError("page closed")
        module._remember_youtube_post_url(page, profile, Mock())

        self.assertEqual(profile[POST_URL_KEY], "https://youtube.com/shorts/abcdefghijk")
