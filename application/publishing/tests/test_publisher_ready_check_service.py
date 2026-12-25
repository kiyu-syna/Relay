import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from application.tracking.profile_management_service import ProfileManagementService
from application.publishing.publisher_ready_check_service import PublisherReadyCheckService
from core.account_alerts import report_account_issue, verification_hold


class PublisherReadyCheckServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.profiles = ProfileManagementService(root / "profiles", root / "state")
        profile = self.profiles.create("2", "Creator")
        profile["tiktok"]["enabled"] = True
        profile["youtube"]["enabled"] = True
        self.profiles.save("2", profile)
        self.service = PublisherReadyCheckService(self.profiles)

    def tearDown(self):
        self.service.stop()
        self.temp.cleanup()

    def test_ready_result_is_cached_until_expiry(self):
        result = {
            "tiktok": {
                "status": "ready",
                "ready": True,
                "message": "TikTok Studio sẵn sàng.",
            }
        }
        with patch.object(self.service, "_check_profile_platforms", return_value=result) as check:
            first = self.service.ensure_ready("2", ("tiktok",))
            second = self.service.ensure_ready("2", ("tiktok",))

        self.assertTrue(first["ready"])
        self.assertTrue(second["ready"])
        check.assert_called_once()
        state = self.service.snapshot()["checks"][0]
        self.assertEqual(state["status"], "ready")
        self.assertTrue(state["checked_at"].endswith("Z"))

    def test_failed_account_is_reported_with_platform_message(self):
        result = {
            "youtube": {
                "status": "login_required",
                "ready": False,
                "message": "YouTube đã hết phiên đăng nhập.",
            }
        }
        with patch.object(self.service, "_check_profile_platforms", return_value=result):
            checked = self.service.ensure_ready("2", ("youtube",))

        self.assertFalse(checked["ready"])
        self.assertIn("hết phiên", checked["message"])
        self.assertEqual(checked["checks"][0]["status"], "login_required")

    def test_new_hold_blocks_a_cached_ready_result_until_a_live_recheck(self):
        ready = {"status": "ready", "ready": True, "message": "Sẵn sàng."}
        browser = SimpleNamespace(contexts=[object()])
        with patch("application.publishing.publisher_ready_check_service.connected_browser_profile", return_value=nullcontext(browser)), \
             patch("application.publishing.publisher_ready_check_service.create_background_page", return_value=object()), \
             patch.object(self.service, "_inspect_platform_page", return_value=ready) as probe:
            self.assertTrue(self.service.ensure_ready("2", ("tiktok",))["ready"])
            report_account_issue("2", "tiktok", "comments", "Đang có CAPTCHA.")
            self.assertFalse(self.service.ensure_ready("2", ("tiktok",))["ready"])
            probe.assert_called_once()
            self.assertTrue(self.service.recheck_account("2", "tiktok")["ready"])
            self.assertIsNone(verification_hold("2", "tiktok"))
            self.assertEqual(probe.call_count, 2)

    def test_x_and_instagram_are_checked_on_their_own_pages(self):
        profile = self.profiles.load("2")
        profile["x"] = {"enabled": True}
        profile["instagram"] = {"enabled": True}
        self.profiles.save("2", profile)

        class Page:
            def __init__(self, url):
                self.url = url
                self.visited = ""

            def goto(self, url, **_kwargs):
                self.visited = url

        with patch("application.publishing.publisher_ready_check_service.is_captcha_present", return_value=False):
            x_page = Page("https://x.com/i/flow/login")
            result = self.service._inspect_platform_page(x_page, "x", profile)
            self.assertEqual(x_page.visited, "https://x.com/home")
            self.assertEqual(result["status"], "login_required")
            self.assertIn("X", result["message"])

            ig_page = Page("https://www.instagram.com/accounts/login/")
            result = self.service._inspect_platform_page(ig_page, "instagram", profile)
            self.assertEqual(ig_page.visited, "https://www.instagram.com/")
            self.assertEqual(result["status"], "login_required")

            # Threads' home page looks the same signed out, so the check opens the composer's own address.
            threads_page = Page("https://www.threads.com/login?next=%2Fintent%2Fpost")
            result = self.service._inspect_platform_page(threads_page, "threads", profile)
            self.assertEqual(threads_page.visited, "https://www.threads.com/intent/post")
            self.assertEqual(result["status"], "login_required")

            threads_page.url = "https://www.threads.com/intent/post"
            with patch.object(self.service, "_visible", return_value=True):
                result = self.service._inspect_platform_page(threads_page, "threads", profile)
            self.assertTrue(result["ready"])

    def test_sign_in_check_uses_the_common_browser_configuration(self):
        profile = self.profiles.load("2")
        profile["browser"] = {**(profile.get("browser") or {}), "headless": False}
        seen = {}

        class Boom(Exception):
            pass

        def fake_connect(_browser_id, _api, profile_config=None, **_kwargs):
            seen["browser"] = dict(profile_config["browser"])
            raise Boom("stop here")

        with patch("application.publishing.publisher_ready_check_service.connected_browser_profile", fake_connect):
            self.service._check_profile_platforms("2", profile, ("tiktok",))
        self.assertNotIn("force_headless", seen["browser"])
        self.assertFalse(profile["browser"]["headless"])  # the saved profile itself is untouched

    def test_each_platform_is_stored_as_soon_as_it_is_checked(self):
        import contextlib
        from types import SimpleNamespace

        profile = self.profiles.load("2")
        seen_before_second = {}

        @contextlib.contextmanager
        def fake_connect(*_args, **_kwargs):
            yield SimpleNamespace(contexts=[object()])

        def inspect(page, platform, _profile):
            if platform == "youtube":
                seen_before_second.update(self.service._state("2", "tiktok"))
            return {"status": "ready", "ready": True, "message": platform}

        base = "application.publishing.publisher_ready_check_service."
        with patch(base + "connected_browser_profile", fake_connect), patch(
            base + "create_background_page", return_value=object()
        ), patch(base + "_close_page_quietly"), patch.object(
            self.service, "_inspect_platform_page", side_effect=inspect
        ):
            checked = self.service.ensure_ready("2", ("tiktok", "youtube"), force=True)

        self.assertTrue(checked["ready"])
        self.assertEqual(seen_before_second.get("status"), "ready")  # tiktok was already stored

    def test_x_and_instagram_are_accepted_platforms(self):
        profile = self.profiles.load("2")
        profile["x"] = {"enabled": True}
        profile["instagram"] = {"enabled": True}
        self.profiles.save("2", profile)
        result = {p: {"status": "ready", "ready": True, "message": "ok"} for p in ("x", "instagram")}
        with patch.object(self.service, "_check_profile_platforms", return_value=result):
            checked = self.service.ensure_ready("2", ("x", "instagram"))
        self.assertTrue(checked["ready"])

    def test_disabled_platform_is_rejected_before_browser_check(self):
        with self.assertRaisesRegex(ValueError, "chưa bật nền tảng"):
            self.service.ensure_ready("2", ("facebook",))


if __name__ == "__main__":
    unittest.main()
