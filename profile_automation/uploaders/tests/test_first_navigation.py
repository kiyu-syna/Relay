import unittest
from unittest.mock import Mock, patch

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from profile_automation.uploaders.first_navigation import goto_with_diagnostics


class GotoWithDiagnosticsTests(unittest.TestCase):
    def test_returns_the_page_when_it_loads(self):
        page = Mock()

        with patch("profile_automation.uploaders.first_navigation.log_browser_state") as log:
            result = goto_with_diagnostics(page, "https://x.test", wait_until="commit", profile={})

        self.assertIs(result, page)
        log.assert_not_called()

    def test_a_timeout_records_the_browser_state_and_is_raised_unchanged(self):
        page = Mock()
        page.goto.side_effect = PlaywrightTimeoutError("Timeout 60000ms exceeded.")

        with patch("profile_automation.uploaders.first_navigation.log_browser_state") as log:
            with self.assertRaises(PlaywrightTimeoutError):
                goto_with_diagnostics(page, "https://x.test", wait_until="commit", label="Facebook", profile={"id": "3"})

        log.assert_called_once()
        self.assertEqual(log.call_args.kwargs["url"], "https://x.test")
        self.assertEqual(log.call_args.kwargs["profile"], {"id": "3"})
        page.close.assert_not_called()

    def test_a_stuck_tab_is_replaced_by_one_chrome_opens(self):
        page = Mock()
        page.goto.side_effect = PlaywrightTimeoutError("Timeout 25000ms exceeded.")
        fresh = Mock()

        with patch("profile_automation.uploaders.first_navigation.log_browser_state"), patch(
            "profile_automation.uploaders.first_navigation._open_through_chrome", return_value=fresh
        ) as opener:
            result = goto_with_diagnostics(page, "https://x.test", wait_until="commit", profile={"id": "3"})

        self.assertIs(result, fresh)
        self.assertEqual(page.goto.call_args.kwargs["timeout"], 25000)
        self.assertEqual(opener.call_args.args[3], 35)

    def test_other_errors_are_not_logged_as_a_stall(self):
        page = Mock()
        page.goto.side_effect = RuntimeError("net::ERR_NAME_NOT_RESOLVED")

        with patch("profile_automation.uploaders.first_navigation.log_browser_state") as log:
            with self.assertRaises(RuntimeError):
                goto_with_diagnostics(page, "https://x.test", wait_until="commit", profile={})

        log.assert_not_called()


if __name__ == "__main__":
    unittest.main()
