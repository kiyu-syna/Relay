import unittest
import unittest.mock

from services.browser import fingerprint_traits as traits
from services.browser.local_chromium_config import LocalProxyConfig


class FingerprintTraitsTests(unittest.TestCase):
    def setUp(self):
        traits._cache.clear()

    def test_without_a_proxy_the_real_time_zone_and_language_stay(self):
        args = traits.profile_fingerprint_args(7, None)
        self.assertIn("--fingerprint=7", args)
        self.assertIn("--fingerprint-platform=windows", args)
        self.assertTrue(any(item.startswith("--window-size=") for item in args))
        self.assertFalse(any(item.startswith(("--timezone", "--lang", "--accept-lang")) for item in args))

    def test_webrtc_is_kept_on_the_proxy_only_when_there_is_one(self):
        self.assertNotIn("--disable-non-proxied-udp", traits.profile_fingerprint_args(7, None))
        with unittest.mock.patch.object(traits, "_fetch_geo", return_value=None):
            args = traits.profile_fingerprint_args(7, {"enabled": True, "server": "1.2.3.4:8080"})
        self.assertIn("--disable-non-proxied-udp", args)

    def test_time_zone_and_language_follow_the_proxy_address(self):
        proxy = LocalProxyConfig(server="1.2.3.4:8080")
        fake = lambda _proxy: {"country": "US", "timezone": "America/New_York", "ip": "1.2.3.4"}
        geo = traits.proxy_geo(proxy, fetch=fake)
        args = traits.fingerprint_traits(5, geo).launch_args()
        self.assertIn("--timezone=America/New_York", args)
        self.assertIn("--lang=en-US", args)
        self.assertIn("--accept-lang=en-US,en", args)

    def test_vietnamese_proxy_keeps_english_as_a_fallback_language(self):
        args = traits.fingerprint_traits(1, {"country": "VN", "timezone": "Asia/Ho_Chi_Minh"}).launch_args()
        self.assertIn("--accept-lang=vi-VN,vi,en-US,en", args)

    def test_lookup_is_remembered_and_a_failure_is_not_retried_at_once(self):
        proxy = LocalProxyConfig(server="9.9.9.9:1", username="u", password="p")
        calls = []
        clock = [0.0]

        def fetch(_proxy):
            calls.append(1)
            return None

        for _ in range(3):
            self.assertIsNone(traits.proxy_geo(proxy, fetch=fetch, now=lambda: clock[0]))
        self.assertEqual(len(calls), 1)
        clock[0] = traits.GEO_RETRY_SECONDS + 1
        traits.proxy_geo(proxy, fetch=fetch, now=lambda: clock[0])
        self.assertEqual(len(calls), 2)

    def test_two_seeds_can_get_different_window_sizes(self):
        sizes = {traits.fingerprint_traits(seed).window_size for seed in range(len(traits.WINDOW_SIZES))}
        self.assertEqual(len(sizes), len(traits.WINDOW_SIZES))


if __name__ == "__main__":
    unittest.main()
