import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from profile_automation.uploaders import tiktok_cooldown, upload_cooldown
from services.runtime.workload_coordinator import WorkloadCancelled


class TikTokCooldownTests(unittest.TestCase):
    def setUp(self):
        # Never touch the real cooldown file: clearing it would erase the last real
        # upload time of every profile.
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = patch.object(
            upload_cooldown,
            "_file_path",
            side_effect=lambda platform: Path(self._tmp.name) / f"{platform}_upload_cooldown.json",
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_previous_upload_has_zero_cooldown(self):
        rem = tiktok_cooldown.get_tiktok_remaining_cooldown("test_prof_1", 600)
        self.assertEqual(rem, 0.0)

    def test_recorded_upload_calculates_remaining_cooldown(self):
        now = time.time()
        # 300 seconds (5 mins) ago
        tiktok_cooldown.record_tiktok_upload("test_prof_1", timestamp=now - 300)

        # Min interval is 600s (10 mins) -> remaining should be approx 300s
        rem = tiktok_cooldown.get_tiktok_remaining_cooldown("test_prof_1", 600)
        self.assertTrue(295 <= rem <= 305)

        # Profile 2 was not uploaded, so remaining should be 0
        rem_p2 = tiktok_cooldown.get_tiktok_remaining_cooldown("test_prof_2", 600)
        self.assertEqual(rem_p2, 0.0)

    def test_cooldown_expires_after_interval(self):
        now = time.time()
        # 700 seconds ago (> 600s interval)
        tiktok_cooldown.record_tiktok_upload("test_prof_1", timestamp=now - 700)

        rem = tiktok_cooldown.get_tiktok_remaining_cooldown("test_prof_1", 600)
        self.assertEqual(rem, 0.0)

    def test_wait_for_tiktok_cooldown_respects_cancel_event(self):
        now = time.time()
        tiktok_cooldown.record_tiktok_upload("test_prof_1", timestamp=now - 100)

        cancel_ev = threading.Event()
        cancel_ev.set()

        with self.assertRaises(WorkloadCancelled):
            tiktok_cooldown.wait_for_tiktok_cooldown(
                "test_prof_1",
                min_interval_seconds=600,
                cancel_event=cancel_ev,
            )

    def test_wait_for_tiktok_cooldown_zero_delay_returns_immediately(self):
        waited = tiktok_cooldown.wait_for_tiktok_cooldown("fresh_profile", 600)
        self.assertEqual(waited, 0.0)


if __name__ == "__main__":
    unittest.main()
