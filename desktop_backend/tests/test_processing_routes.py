import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.processing import processor_registry
from application.workflows.video_job_store import VideoJobStore
from desktop_backend.routers import processing
from profile_automation.watchers.douyin_video import DouyinVideo


def make_video(video_id: str) -> DouyinVideo:
    return DouyinVideo(
        aweme_id=video_id,
        share_url=f"https://www.douyin.com/video/{video_id}",
        desc="Mô tả",
        create_time=100,
        duration_ms=12_000,
        like_count=1,
        play_count=2,
        author_uid="author",
        author_nickname="Tester",
    )


class ProcessingRoutesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        registry_path = patch.object(processor_registry, "_registry_path", return_value=self.root / "processor.json")
        registry_path.start()
        self.addCleanup(registry_path.stop)
        self.jobs = VideoJobStore(str(self.root / "jobs.json"))
        app = FastAPI()
        processing.register_routes(app, SimpleNamespace(jobs=self.jobs), [])
        self.client = TestClient(app)
        self.output_dir = self.root / "out"
        self.output_dir.mkdir()
        self.jobs.ensure_job("1", make_video("100"), {"tiktok": {"enabled": True}})
        self.jobs.request_processing(
            "1", "100",
            {"request_id": "r1", "input_path": "in.mp4", "output_dir": str(self.output_dir), "preset_id": "p1"},
        )

    def ref(self, **extra):
        return {"profile_id": "1", "video_id": "100", "request_id": "r1", **extra}

    def test_a_processor_reports_in_and_relay_shows_its_presets_and_queue(self):
        before = self.client.get("/api/processing/status").json()
        self.assertFalse(before["online"])
        self.assertEqual(before["queued"], 1)

        reply = self.client.post(
            "/api/processing/heartbeat",
            json={"processor_id": "dc", "name": "DynaCut", "presets": [{"id": "p1", "name": "Phim"}], "active": []},
        )

        self.assertEqual(reply.json(), {"ok": True, "cancel": []})
        after = self.client.get("/api/processing/status").json()
        self.assertTrue(after["online"])
        self.assertEqual(after["presets"], [{"id": "p1", "name": "Phim"}])

    def test_claim_progress_and_complete(self):
        claimed = self.client.post("/api/processing/claim", json={"processor_id": "dc"}).json()["job"]
        self.assertEqual(claimed["request_id"], "r1")
        self.assertEqual(claimed["input_path"], "in.mp4")
        self.assertIsNone(self.client.post("/api/processing/claim", json={"processor_id": "dc"}).json()["job"])

        progress = self.client.post(
            "/api/processing/progress", json=self.ref(step="dub", progress=40, batch_id="b1", message="Đang lồng tiếng")
        )
        self.assertEqual(progress.status_code, 200)
        request = self.jobs.get_job("1", "100")["processing"]
        self.assertEqual((request["step"], request["progress"], request["batch_id"]), ("dub", 40, "b1"))

        result = self.output_dir / "100_dynacut.mp4"
        result.write_bytes(b"x")
        done = self.client.post("/api/processing/complete", json=self.ref(output_path=str(result)))
        self.assertEqual(done.status_code, 200)
        request = self.jobs.get_job("1", "100")["processing"]
        self.assertEqual((request["state"], request["output_path"]), ("done", str(result)))

    def test_a_result_outside_the_processing_folder_is_refused(self):
        stray = self.root / "elsewhere.mp4"
        stray.write_bytes(b"x")

        refused = self.client.post("/api/processing/complete", json=self.ref(output_path=str(stray)))

        self.assertEqual(refused.status_code, 400)
        self.assertEqual(self.jobs.get_job("1", "100")["processing"]["state"], "queued")

    def test_a_missing_result_file_is_refused(self):
        refused = self.client.post(
            "/api/processing/complete", json=self.ref(output_path=str(self.output_dir / "nope.mp4"))
        )
        self.assertEqual(refused.status_code, 400)

    def test_fail_records_the_reason(self):
        self.client.post("/api/processing/fail", json=self.ref(message="Hết số dư"))
        request = self.jobs.get_job("1", "100")["processing"]
        self.assertEqual((request["state"], request["message"]), ("failed", "Hết số dư"))

    def test_reports_about_an_unknown_request_are_rejected(self):
        for path, extra in (
            ("progress", {}),
            ("fail", {}),
            ("complete", {"output_path": str(self.output_dir / "x.mp4")}),
        ):
            reply = self.client.post(f"/api/processing/{path}", json={**self.ref(**extra), "request_id": "old"})
            self.assertEqual(reply.status_code, 404, path)

    def test_rendering_waits_while_a_video_is_being_published(self):
        self.jobs.ensure_job("1", make_video("200"), {"tiktok": {"enabled": True}})
        self.jobs.set_status("1", "200", "uploading")

        reply = self.client.post("/api/processing/claim", json={"processor_id": "dc"}).json()

        self.assertEqual(reply, {"job": None, "reason": "uploading"})
        self.assertEqual(self.jobs.get_job("1", "100")["processing"]["state"], "queued")

    def test_a_cancelled_video_is_named_in_the_heartbeat_reply_so_the_processor_stops(self):
        self.client.post("/api/processing/claim", json={"processor_id": "dc"})
        self.jobs.cancel_job("1", "100")

        reply = self.client.post(
            "/api/processing/heartbeat", json={"processor_id": "dc", "presets": [], "active": ["r1"]}
        ).json()

        self.assertEqual(reply["cancel"], ["r1"])


if __name__ == "__main__":
    unittest.main()
