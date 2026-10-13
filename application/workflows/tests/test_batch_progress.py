import tempfile
import unittest
from pathlib import Path

from application.workflows.video_job_store import VideoJobStore, _STORE_LOCK


def seed(store, profile_id, video_id, status, batch_id="b1", dismissed=False):
    key = store.job_key(profile_id, video_id)
    with _STORE_LOCK:
        data = store._load_unlocked()
        data["jobs"][key] = {
            "profile_id": profile_id,
            "video_id": video_id,
            "status": status,
            "batch_id": batch_id,
            "batch_name": "Lô thử",
            "dismissed_at": "x" if dismissed else "",
        }
        store._save_unlocked(data)


class BatchProgressTests(unittest.TestCase):
    def test_counts_each_outcome_and_remaining(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = VideoJobStore(str(Path(tmp) / "jobs.json"))
            seed(store, "1", "a", "completed")
            seed(store, "1", "b", "failed_upload")
            seed(store, "1", "c", "cancelled")
            seed(store, "1", "d", "uploading")
            seed(store, "1", "e", "completed", batch_id="other")
            seed(store, "1", "f", "uploading", dismissed=True)

            self.assertEqual(
                store.batch_progress("b1"),
                {"total": 4, "completed": 1, "failed": 1, "cancelled": 1, "remaining": 1},
            )

    def test_unknown_or_empty_batch_is_all_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = VideoJobStore(str(Path(tmp) / "jobs.json"))
            self.assertEqual(store.batch_progress("")["total"], 0)
            self.assertEqual(store.batch_progress("nope")["total"], 0)


if __name__ == "__main__":
    unittest.main()
