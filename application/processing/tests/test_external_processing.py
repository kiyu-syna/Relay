import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from application.processing import processor_registry
from application.processing.external_processing import (
    LAST_USED_PRESET,
    ExternalProcessing,
    ProcessingCancelled,
    ProcessingFailed,
    processing_settings,
)
from application.workflows.profile_worker import ProfileWorker
from application.workflows.video_job_store import VideoJobStore
from profile_automation.watchers.douyin_video import DouyinVideo
from services.publishing.video_validation_service import InvalidVideoFileError


def make_video(video_id: str = "100") -> DouyinVideo:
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


class FakeRegistry:
    def __init__(self, online=True):
        self.online = online

    def status(self):
        return {"online": self.online}


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        self.now += 400
        return self.now


class ProcessingTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = VideoJobStore(str(self.root / "jobs.json"))
        self.video = make_video()
        self.profile = {
            "id": "1",
            "tiktok": {"enabled": True},
            "processing": {"enabled": True, "preset_id": "p1", "preset_name": "Kênh phim"},
        }
        self.store.ensure_job("1", self.video, self.profile)
        self.input_path = str(self.root / "100.mp4")
        Path(self.input_path).write_bytes(b"source")

    def processing(self, **kwargs):
        kwargs.setdefault("registry", FakeRegistry())
        kwargs.setdefault("poll_seconds", 0.01)
        return ExternalProcessing(self.store, **kwargs)

    def finish_in_background(self, outcome="done", message="", name="100_dynacut.mp4"):
        """Play the processor: take the request, then report its end."""
        result = {}

        def work():
            claimed = None
            for _ in range(500):
                claimed = self.store.claim_processing("dynacut-1")
                if claimed:
                    break
                threading.Event().wait(0.01)
            result["claimed"] = claimed
            if not claimed:
                return
            output = Path(claimed["output_dir"]) / name
            if outcome == "done":
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"processed")
                self.store.update_processing(
                    "1", "100", claimed["request_id"], state="done", output_path=str(output)
                )
            else:
                self.store.update_processing(
                    "1", "100", claimed["request_id"], state="failed", message=message
                )

        thread = threading.Thread(target=work)
        thread.start()
        self.addCleanup(thread.join)
        return result


class ProcessingSettingsTests(unittest.TestCase):
    def test_settings_are_always_complete(self):
        self.assertEqual(
            processing_settings({}),
            {"enabled": False, "preset_id": LAST_USED_PRESET, "preset_name": ""},
        )
        self.assertEqual(
            processing_settings({"processing": {"enabled": 1, "preset_id": " p1 ", "preset_name": "A"}}),
            {"enabled": True, "preset_id": "p1", "preset_name": "A"},
        )


class ExternalProcessingTests(ProcessingTestCase):
    def test_waits_for_the_processor_and_returns_its_file(self):
        outcome = self.finish_in_background()
        with patch("application.processing.external_processing.processing_output_dir", return_value=str(self.root / "out")):
            path = self.processing().run("1", "100", self.profile, self.input_path)

        self.assertTrue(os.path.isfile(path))
        self.assertEqual(Path(path).name, "100_dynacut.mp4")
        claimed = outcome["claimed"]
        self.assertEqual(claimed["preset_id"], "p1")
        self.assertEqual(claimed["preset_name"], "Kênh phim")
        self.assertEqual(claimed["input_path"], self.input_path)
        self.assertEqual(claimed["profile_id"], "1")
        self.assertEqual(claimed["video_id"], "100")
        self.assertEqual(self.store.get_job("1", "100")["status"], "processing")

    def test_a_failed_request_raises_with_the_processors_message(self):
        self.finish_in_background(outcome="failed", message="Hết số dư")
        with self.assertRaisesRegex(ProcessingFailed, "Hết số dư"):
            self.processing().run("1", "100", self.profile, self.input_path)

    def test_a_cancelled_job_stops_the_wait(self):
        def cancel_soon():
            for _ in range(500):
                if (self.store.get_job("1", "100") or {}).get("status") == "processing":
                    self.store.cancel_job("1", "100")
                    return
                threading.Event().wait(0.01)

        thread = threading.Thread(target=cancel_soon)
        thread.start()
        self.addCleanup(thread.join)
        with self.assertRaises(ProcessingCancelled):
            self.processing().run("1", "100", self.profile, self.input_path)
        self.assertEqual(self.store.get_job("1", "100")["processing"]["state"], "cancelled")

    def test_a_finished_request_for_the_same_video_is_not_processed_again(self):
        output = self.root / "done.mp4"
        output.write_bytes(b"processed")
        request = self.store.request_processing(
            "1", "100", {"request_id": "r1", "input_path": self.input_path, "output_dir": str(self.root)}
        )
        self.store.update_processing("1", "100", request["request_id"], state="done", output_path=str(output))

        path = self.processing().run("1", "100", self.profile, self.input_path)

        self.assertEqual(path, str(output))
        self.assertEqual(self.store.get_job("1", "100")["processing"]["request_id"], "r1")

    def test_an_open_request_is_resumed_after_a_restart_instead_of_replaced(self):
        self.store.request_processing(
            "1", "100", {"request_id": "r1", "input_path": self.input_path, "output_dir": str(self.root)}
        )
        # Re-entering the pipeline resets the job to "downloaded" before the processing step runs.
        self.store.set_download_path("1", "100", self.input_path)
        output = self.root / "late.mp4"
        output.write_bytes(b"processed")

        def finish():
            for _ in range(500):
                job = self.store.get_job("1", "100")
                if job["status"] == "processing":
                    self.store.update_processing("1", "100", "r1", state="done", output_path=str(output))
                    return
                threading.Event().wait(0.01)

        thread = threading.Thread(target=finish)
        thread.start()
        self.addCleanup(thread.join)

        path = self.processing().run("1", "100", self.profile, self.input_path)

        self.assertEqual(path, str(output))
        self.assertEqual(self.store.get_job("1", "100")["processing"]["request_id"], "r1")

    def test_a_retry_after_failure_makes_a_new_request(self):
        self.store.request_processing(
            "1", "100", {"request_id": "old", "input_path": self.input_path, "output_dir": str(self.root)}
        )
        self.store.update_processing("1", "100", "old", state="failed", message="x")
        self.finish_in_background()
        with patch("application.processing.external_processing.processing_output_dir", return_value=str(self.root / "out")):
            self.processing().run("1", "100", self.profile, self.input_path)

        self.assertNotEqual(self.store.get_job("1", "100")["processing"]["request_id"], "old")

    def test_gives_up_when_no_processor_ever_shows_up(self):
        registry = FakeRegistry(online=False)
        with self.assertRaisesRegex(ProcessingFailed, "DynaCut"):
            self.processing(registry=registry, clock=FakeClock()).run("1", "100", self.profile, self.input_path)
        self.assertEqual(self.store.get_job("1", "100")["processing"]["state"], "failed")

    def test_stopping_the_profile_interrupts_the_wait(self):
        stop = threading.Event()
        stop.set()
        with self.assertRaises(InterruptedError):
            self.processing().run("1", "100", self.profile, self.input_path, stop)


class ProcessingQueueTests(ProcessingTestCase):
    def queue(self, video_id, created_at, **extra):
        video = make_video(video_id)
        self.store.ensure_job("1", video, self.profile)
        self.store.request_processing("1", video_id, {"request_id": f"r{video_id}", "input_path": "x", "output_dir": "y", **extra})
        data = self.store._load_unlocked()
        data["jobs"][f"1:{video_id}"]["processing"]["created_at"] = created_at
        self.store._save_unlocked(data)

    def test_the_oldest_queued_request_is_claimed_first_and_only_once(self):
        self.queue("200", "2026-01-01T10:00:02")
        self.queue("300", "2026-01-01T10:00:01")

        first = self.store.claim_processing("p")
        second = self.store.claim_processing("p")
        third = self.store.claim_processing("p")

        self.assertEqual((first["video_id"], second["video_id"]), ("300", "200"))
        self.assertIsNone(third)
        self.assertEqual(first["state"], "running")

    def test_a_request_the_processor_stopped_reporting_goes_back_in_the_queue(self):
        self.queue("200", "2026-01-01T10:00:00")
        self.store.claim_processing("p")
        data = self.store._load_unlocked()
        data["jobs"]["1:200"]["processing"]["updated_at"] = (datetime.now() - timedelta(minutes=10)).isoformat(timespec="seconds")
        self.store._save_unlocked(data)

        self.assertEqual(self.store.requeue_stale_processing(120), 1)
        self.assertEqual(self.store.get_job("1", "200")["processing"]["state"], "queued")
        self.assertEqual(self.store.processing_counts(), {"queued": 1, "running": 0})

    def test_heartbeat_keeps_running_requests_and_names_the_ones_to_abandon(self):
        self.queue("200", "2026-01-01T10:00:00")
        self.store.claim_processing("p")
        self.store.cancel_job("1", "100")

        self.assertEqual(self.store.touch_processing(["r200", "gone"]), ["gone"])

        self.store.dismiss_job("1", "200")
        self.assertEqual(self.store.touch_processing(["r200"]), ["r200"])

    def test_uploads_in_progress_are_noticed(self):
        self.assertFalse(self.store.has_uploading_jobs())
        self.store.set_status("1", "100", "uploading")
        self.assertTrue(self.store.has_uploading_jobs())

    def test_a_late_report_for_a_replaced_request_changes_nothing(self):
        self.queue("200", "2026-01-01T10:00:00")
        self.assertIsNone(self.store.update_processing("1", "200", "other", state="done"))
        self.assertEqual(self.store.get_job("1", "200")["processing"]["state"], "queued")


class ProcessorRegistryTests(unittest.TestCase):
    def test_online_only_while_the_heartbeat_is_recent_and_presets_are_cleaned(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            processor_registry, "_registry_path", return_value=Path(temp) / "processor.json"
        ):
            self.assertFalse(processor_registry.status()["online"])
            processor_registry.report(
                "dynacut-1",
                "DynaCut",
                [{"id": "a", "name": "Phim"}, {"id": "a", "name": "Trùng"}, {"id": "", "name": "x"}, "bad"],
            )

            report = processor_registry.status()
            self.assertTrue(report["online"])
            self.assertEqual(report["presets"], [{"id": "a", "name": "Phim"}])
            later = report["last_seen"] + processor_registry.ONLINE_WITHIN_SECONDS + 1
            self.assertFalse(processor_registry.status(now=later)["online"])
            self.assertEqual(processor_registry.status(now=later)["presets"], report["presets"])


class WorkerProcessingTests(ProcessingTestCase):
    def worker(self, **overrides):
        worker = ProfileWorker({**self.profile, **overrides})
        worker.job_store = self.store
        return worker

    def test_a_video_goes_through_untouched_when_processing_is_off(self):
        worker = self.worker(processing={"enabled": False})
        with patch("application.workflows.profile_worker.ExternalProcessing") as external:
            path, error = worker.process_externally(self.video, self.input_path)

        self.assertEqual((path, error), (self.input_path, None))
        external.assert_not_called()

    def test_a_video_the_user_picked_is_never_processed(self):
        worker = self.worker()
        worker.external_processing = False
        with patch("application.workflows.profile_worker.ExternalProcessing") as external:
            path, error = worker.process_externally(self.video, self.input_path)

        self.assertEqual((path, error), (self.input_path, None))
        external.assert_not_called()

    def test_the_processed_file_replaces_the_download_for_publishing(self):
        worker = self.worker()
        with patch("application.workflows.profile_worker.ExternalProcessing") as external, patch(
            "application.workflows.profile_worker.validate_video_file"
        ) as validate:
            external.return_value.run.return_value = "C:/out/100_dynacut.mp4"
            path, error = worker.process_externally(self.video, self.input_path)

        self.assertEqual((path, error), ("C:/out/100_dynacut.mp4", None))
        validate.assert_called_once_with("C:/out/100_dynacut.mp4", require_audio=True)

    def test_a_processing_failure_marks_the_job_failed_and_tells_telegram(self):
        worker = self.worker()
        with patch("application.workflows.profile_worker.ExternalProcessing") as external, patch(
            "application.workflows.profile_worker.send_error_notification"
        ) as notify:
            external.return_value.run.side_effect = ProcessingFailed("Hết số dư")
            path, error = worker.process_externally(self.video, self.input_path)

        self.assertEqual(path, "")
        self.assertEqual(error["status"], "failed_processing")
        job = self.store.get_job("1", "100")
        self.assertEqual(job["status"], "failed_processing")
        self.assertIn("Hết số dư", job["last_error"])
        notify.assert_called_once()

    def test_an_unusable_result_file_is_a_failure_not_a_publish(self):
        worker = self.worker()
        with patch("application.workflows.profile_worker.ExternalProcessing") as external, patch(
            "application.workflows.profile_worker.validate_video_file", side_effect=InvalidVideoFileError("hỏng")
        ), patch("application.workflows.profile_worker.send_error_notification"):
            external.return_value.run.return_value = "C:/out/bad.mp4"
            path, error = worker.process_externally(self.video, self.input_path)

        self.assertEqual((path, error["status"]), ("", "failed_processing"))

    def test_cancelling_while_processing_ends_the_job_quietly(self):
        worker = self.worker()
        with patch("application.workflows.profile_worker.ExternalProcessing") as external:
            external.return_value.run.side_effect = ProcessingCancelled("hủy")
            path, error = worker.process_externally(self.video, self.input_path)

        self.assertEqual((path, error), ("", {"status": "cancelled", "results": {}}))

    def test_publishing_uses_the_processed_file_and_both_files_are_cleaned_up_afterwards(self):
        worker = self.worker()
        processed = self.root / "100_dynacut.mp4"
        processed.write_bytes(b"processed")
        monitor = type("Monitor", (), {"mark_processed": lambda self, video: None, "mark_ignored": lambda self, video: None})()
        source = {"source_key": "s", "platform": "douyin", "target_sec_uid": "u", "target_display_name": "Nguồn"}
        uploaded = []

        def upload(video, video_path, *args, **kwargs):
            uploaded.append(video_path)
            return {"tiktok": True}

        with patch.object(worker, "resolve_caption", return_value=(self.profile, 0)), patch.object(
            worker, "download_video", return_value=(self.input_path, None)
        ), patch.object(worker, "validate_video", return_value=None), patch.object(
            worker, "process_externally", return_value=(str(processed), None)
        ), patch.object(worker, "upload_platforms", side_effect=upload), patch(
            "application.workflows.profile_worker.send_video_upload_summary_notification"
        ):
            outcome = worker.process_video(self.video, source, monitor)

        self.assertEqual(outcome["status"], "completed")
        self.assertEqual(uploaded, [str(processed)])
        self.assertFalse(processed.exists())
        self.assertFalse(Path(self.input_path).exists())
        self.assertEqual(self.store.get_job("1", "100")["download_path"], "")

    def test_a_video_that_failed_processing_is_not_published(self):
        worker = self.worker()
        monitor = type("Monitor", (), {"mark_processed": lambda self, video: None, "mark_ignored": lambda self, video: None})()
        source = {"source_key": "s", "platform": "douyin", "target_sec_uid": "u", "target_display_name": "Nguồn"}
        failure = {"status": "failed_processing", "results": {}, "error": "x"}

        with patch.object(worker, "resolve_caption", return_value=(self.profile, 0)), patch.object(
            worker, "download_video", return_value=(self.input_path, None)
        ), patch.object(worker, "validate_video", return_value=None), patch.object(
            worker, "process_externally", return_value=("", failure)
        ), patch.object(worker, "upload_platforms") as upload:
            outcome = worker.process_video(self.video, source, monitor)

        self.assertEqual(outcome, failure)
        upload.assert_not_called()
        self.assertTrue(Path(self.input_path).exists())

    def test_a_failed_processing_job_can_be_retried(self):
        self.store.set_download_path("1", "100", self.input_path)
        self.store.set_status("1", "100", "failed_processing", error="x")

        self.assertIsNone(self.store.claim("1", "100") or None)
        retried = self.store.retry_job("1", "100")

        self.assertEqual(retried["status"], "downloaded")


if __name__ == "__main__":
    unittest.main()
