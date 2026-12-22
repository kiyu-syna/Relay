import unittest
from unittest import mock

from core.account_alerts import classify_issue
from profile_automation.watchers.scan_problem import page_problem


class FakePage:
    def __init__(self, url):
        self.url = url


class ScanProblemTest(unittest.TestCase):
    def test_sign_in_and_checks_are_read_from_the_address(self):
        login = page_problem(FakePage("https://www.tiktok.com/login?redirect_url=x"), "TikTok")
        self.assertEqual(classify_issue(login), "login")
        check = page_problem(FakePage("https://www.instagram.com/challenge/?next=/reels/"), "Instagram")
        self.assertEqual(classify_issue(check), "verification")

    def test_captcha_on_the_page(self):
        with mock.patch("profile_automation.browser_utils.is_captcha_present", return_value=True):
            message = page_problem(FakePage("https://www.tiktok.com/@someone"), "TikTok")
        self.assertEqual(classify_issue(message), "captcha")

    def test_nothing_to_say_for_an_ordinary_page(self):
        with mock.patch("profile_automation.browser_utils.is_captcha_present", return_value=False):
            self.assertEqual(page_problem(FakePage("https://www.tiktok.com/@someone"), "TikTok"), "")


if __name__ == "__main__":
    unittest.main()
