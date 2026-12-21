import tempfile
import unittest
from pathlib import Path

from application.discovery.edit_batches import SILENT_AFTER_SECONDS, EditBatchService


class FakeDiscovery:
    def items_for(self, video_ids, limit):
        return [{"video_id": value, "description": f"Video {value}", "download_urls": ["https://x"]} for value in video_ids]


class EditBatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.opened = []
        self.now = 1000.0
        self.service = self.make()

    def make(self):
        def download(item, destination, on_progress=None):
            if item["video_id"] == "broken":
                raise RuntimeError("no")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"video")
            return destination

        return EditBatchService(
            FakeDiscovery(),
            root=self.folder / "edits",
            state_file=self.folder / "state.json",
            download=download,
            launcher=self.opened.append,
            clock=lambda: self.now,
            background=False,
        )

    def batch(self):
        return self.service.list()[0]

    def test_opens_at_once_and_downloads_only_after_start(self):
        batch_id = self.service.create(["one", "broken"])["id"]
        self.assertEqual(self.opened, [f"dynacut://relay-edit?id={batch_id}"])
        self.assertEqual(self.batch()["status"], "setup")
        self.assertEqual(self.service.handoff(batch_id)["videos"], [])
        self.assertFalse((self.folder / "edits" / batch_id / "input").exists())
        self.service.start(batch_id)
        self.assertEqual(self.batch()["status"], "running")
        self.assertEqual([video["state"] for video in self.batch()["videos"]], ["waiting", "failed"])
        self.assertEqual([video["video_id"] for video in self.service.handoff(batch_id)["videos"]], ["one"])
        # A late word from the settings panel does not undo the Start.
        self.service.report(batch_id, "setup", [])
        self.assertEqual(self.batch()["status"], "running")

    def test_a_prepared_panel_is_reused_without_opening_again(self):
        # Never used: nothing is opened ahead.
        self.assertEqual(self.service.create([])["id"], "")
        self.service.create(["one"])
        self.service = self.make()
        self.opened.clear()
        prepared = self.service.create([])["id"]
        with self.assertRaises(RuntimeError):
            self.service.start(prepared)
        self.service.report(prepared, "setup", [], panel_url="http://127.0.0.1:1/panel")
        self.assertEqual(self.service.create(["one"])["id"], prepared)
        self.assertEqual(self.batch()["panel_url"], "http://127.0.0.1:1/panel")
        self.assertEqual(len(self.opened), 1)
        # DynaCut gone quiet: it is opened again and the old address is not shown.
        self.now += 60
        self.service.create(["two"])
        self.assertEqual(len(self.opened), 2)
        self.assertEqual(self.batch()["panel_url"], "")
        self.assertEqual([video["video_id"] for video in self.batch()["videos"]], ["two"])

    def test_videos_leave_the_list_one_by_one(self):
        batch_id = self.service.create(["one", "two"])["id"]
        self.service.start(batch_id)
        with self.assertRaises(RuntimeError):
            self.service.remove_video(batch_id, "one")
        self.service.report(batch_id, "done", [])
        self.service.remove_video(batch_id, "one")
        self.assertEqual([video["video_id"] for video in self.batch()["videos"]], ["two"])
        self.service.remove_video(batch_id, "two")
        self.assertEqual(self.service.list(), [])

    def test_nothing_downloaded_ends_the_batch(self):
        batch_id = self.service.create(["broken"])["id"]
        self.service.start(batch_id)
        self.assertEqual(self.batch()["status"], "done")

    def test_result_must_be_inside_the_output_folder(self):
        batch_id = self.service.create(["one", "two"])["id"]
        self.service.start(batch_id)
        output = Path(self.service.handoff(batch_id)["output_dir"]) / "one.mp4"
        output.write_bytes(b"done")
        stray = self.folder / "stray.mp4"
        stray.write_bytes(b"x")
        self.service.report(batch_id, "done", [
            {"video_id": "one", "state": "done", "progress": 100, "output_path": str(output)},
            {"video_id": "two", "state": "done", "progress": 100, "output_path": str(stray)},
        ])
        states = {video["video_id"]: video["state"] for video in self.batch()["videos"]}
        self.assertEqual(states, {"one": "done", "two": "failed"})

    def test_silence_reads_as_interrupted_and_can_be_opened_again(self):
        batch_id = self.service.create(["one"])["id"]
        self.service.start(batch_id)
        self.service.report(batch_id, "running", [{"video_id": "one", "state": "running", "progress": 40}])
        self.assertEqual(self.batch()["status"], "running")
        self.now += SILENT_AFTER_SECONDS + 1
        self.assertEqual(self.batch()["status"], "interrupted")
        self.service.open(batch_id)
        self.assertEqual(self.batch()["videos"][0]["state"], "waiting")
        self.assertEqual(len(self.opened), 2)

    def test_embedded_runner_survives_start_and_is_removed_after_completion(self):
        batch_id = self.service.create(["one"])["id"]
        runner = "http://127.0.0.1:12345/index.html?runner=1"
        self.service.report(batch_id, "setup", [], panel_url="http://127.0.0.1:12345/", runner_url=runner)
        self.service.start(batch_id)
        self.assertEqual(self.batch()["runner_url"], runner)
        self.service.report(batch_id, "running", [])
        self.assertEqual(self.batch()["runner_url"], runner)
        self.assertEqual(self.make().list()[0]["runner_url"], "")
        self.service.report(batch_id, "done", [])
        self.assertEqual(self.batch()["runner_url"], "")

    def test_dead_panel_is_not_kept_in_a_hidden_iframe(self):
        batch_id = self.service.create(["one"])["id"]
        self.service.report(batch_id, "setup", [], panel_url="http://127.0.0.1:12345/", runner_url="http://127.0.0.1:12345/runner")
        self.now += 60
        self.assertEqual(self.batch()["panel_url"], "")
        self.assertEqual(self.batch()["runner_url"], "")

    def test_removed_batch_is_unknown_and_survives_restart(self):
        self.service.create(["one"])
        self.assertEqual(self.make().list(), [])
        batch_id = self.service.create(["one"])["id"]
        self.service.start(batch_id)
        self.assertEqual(len(self.make().list()), 1)
        self.service.remove(batch_id)
        with self.assertRaises(LookupError):
            self.service.report(batch_id, "running", [])


if __name__ == "__main__":
    unittest.main()
