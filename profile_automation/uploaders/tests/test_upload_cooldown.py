import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from profile_automation.uploaders import upload_cooldown


class UploadCooldownTests(unittest.TestCase):
    def setUp(self):
        # Never touch the real cooldown files.
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = patch.object(
            upload_cooldown,
            "_file_path",
            side_effect=lambda platform: Path(self._tmp.name) / f"{platform}_upload_cooldown.json",
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_interval_defaults_and_conversion(self):
        self.assertEqual(upload_cooldown.interval_seconds({}, "tiktok"), 600.0)
        self.assertEqual(upload_cooldown.interval_seconds({}, "youtube"), 0.0)
        self.assertEqual(upload_cooldown.interval_seconds({"youtube": {"min_interval_minutes": 30}}, "youtube"), 1800.0)
        self.assertEqual(upload_cooldown.interval_seconds({"facebook": {"min_interval_minutes": "x"}}, "facebook"), 0.0)
        self.assertEqual(upload_cooldown.interval_seconds({"facebook": {"min_interval_minutes": 0}}, "facebook"), 0.0)

    def test_each_platform_and_profile_has_its_own_gap(self):
        now = time.time()
        upload_cooldown.record_upload("youtube", "3", timestamp=now - 300)

        self.assertTrue(295 <= upload_cooldown.remaining_cooldown("youtube", "3", 600) <= 305)
        self.assertEqual(upload_cooldown.remaining_cooldown("facebook", "3", 600), 0.0)
        self.assertEqual(upload_cooldown.remaining_cooldown("youtube", "4", 600), 0.0)
        self.assertEqual(upload_cooldown.remaining_cooldown("youtube", "3", 0), 0.0)

    def test_jittered_interval_never_shortens_the_gap(self):
        values = [upload_cooldown.jittered_interval(600) for _ in range(200)]
        self.assertTrue(all(600 <= value <= 600 * (1 + upload_cooldown.INTERVAL_JITTER) for value in values))
        self.assertGreater(len(set(values)), 100)
        self.assertEqual(upload_cooldown.jittered_interval(0), 0.0)
        self.assertEqual(upload_cooldown.jittered_interval(600, jitter=0), 600.0)

    def test_gap_expires(self):
        upload_cooldown.record_upload("facebook", "3", timestamp=time.time() - 700)
        self.assertEqual(upload_cooldown.remaining_cooldown("facebook", "3", 600), 0.0)


if __name__ == "__main__":
    unittest.main()
