from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from application.processing.dynacut_headless import EmbeddedRuntime


class EmbeddedRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.output = self.folder / "output"
        self.output.mkdir()
        self.runtime = EmbeddedRuntime({"token": "admin-secret", "origin": "http://127.0.0.1:45123", "relay": {"host": "127.0.0.1", "port": 1234, "token": "relay-secret"}}, None)
        self.runtime.storage_file = self.folder / "settings.json"
        self.runtime.relay = Mock(return_value={"output_dir": str(self.output), "status": "running", "videos": []})
        self.runtime.local = Mock(return_value={})
        self.runtime.configure_license = Mock()
        self.runtime.open("a" * 32)
        self.session = self.runtime.sessions["a" * 32]

    def rpc(self, method, args=None):
        return self.runtime.rpc(self.session["token"], method, args or [])

    def test_urls_only_expose_scoped_session_token(self):
        panel, runner = self.runtime.urls(self.session)
        self.assertIn("headless=1", panel)
        self.assertIn("runner=1", runner)
        self.assertNotIn("admin-secret", panel)
        self.assertNotIn("relay-secret", panel)
        with self.assertRaises(RuntimeError):
            self.runtime.rpc("other-page", "storage", [])

    def test_unknown_method_and_arbitrary_backend_path_are_refused(self):
        with self.assertRaises(ValueError):
            self.rpc("call", ["request", {"path": "/api/runtime/license-context", "method": "POST"}])
        for path in ("/api/video-ai/../runtime", "/api/video-ai/%2e%2e/runtime", "https://example.com", "/api/video-ai/a\\b"):
            with self.assertRaises(ValueError):
                self.rpc("call", ["request", {"path": path}])
        with self.assertRaises(ValueError):
            self.rpc("call", ["shell"])
        self.runtime.local.assert_not_called()

    def test_media_import_and_output_must_belong_to_this_edit(self):
        with self.assertRaises(ValueError):
            self.rpc("call", ["request", {"path": "/api/video-ai/projects", "method": "POST", "body": {"source_path": str(self.folder / "private.mp4")}}])
        with self.assertRaises(ValueError):
            self.rpc("call", ["request", {"path": "/api/video-ai/batches", "method": "POST", "body": {"output_folder": str(self.folder), "items": []}}])
        other_project = "b" * 32
        with self.assertRaises(ValueError):
            self.rpc("call", ["request", {"path": "/api/video-ai/projects/" + other_project}])

    def test_background_runner_claims_downloaded_files_once(self):
        source = self.folder / "input.mp4"
        source.write_bytes(b"video")
        self.session.update(status="starting", settings={"settings": {}, "policy": {}})
        self.runtime.relay.return_value = {"output_dir": str(self.output), "status": "downloading"}
        self.assertIsNone(self.rpc("take"))
        self.runtime.relay.return_value = {"output_dir": str(self.output), "status": "running", "videos": [{"video_id": "one", "state": "waiting", "input_path": str(source)}]}
        work = self.rpc("take")
        self.assertEqual(work["files"][0]["path"], str(source.resolve()))
        self.assertEqual(self.session["files"][str(source.resolve())], "one")
        self.assertIsNone(self.rpc("take"))
        self.runtime.local.assert_called_once_with("/api/runtime/media/grant", {"path": str(source.resolve())}, "POST")

    def test_start_preserves_download_on_double_click(self):
        self.runtime.entitlement = Mock(return_value={"plan": "pro"})
        self.assertEqual(self.rpc("start", [{"settings": {}, "policy": {}}]), {"outcome": "started"})
        with self.assertRaises(RuntimeError):
            self.rpc("start", [{}])
        starts = [c for c in self.runtime.relay.call_args_list if c.args[0].endswith("/start")]
        self.assertEqual(len(starts), 1)

    def test_expired_entitlement_never_starts_download(self):
        self.runtime.entitlement = Mock(side_effect=RuntimeError("sign in required"))
        with self.assertRaises(RuntimeError):
            self.rpc("start", [{}])
        self.assertEqual(self.session["status"], "setup")
        self.assertFalse(any(c.args[0].endswith("/start") for c in self.runtime.relay.call_args_list))

    def test_reservation_is_server_checked_and_reused(self):
        self.runtime.central = Mock(return_value={"ok": True, "quota": {"remaining": 4}})
        self.runtime.identity = Mock(return_value={"license_key": "session", "device_id": "device"})
        self.runtime.reserve_batch("video-key")
        self.runtime.reserve_batch("video-key")
        self.runtime.central.assert_called_once()
        self.assertIn("video-key", self.runtime.leases)
        self.runtime.central.return_value = {"ok": False}
        with self.assertRaises(RuntimeError):
            self.runtime.reserve_batch("another-key")
        self.assertNotIn("another-key", self.runtime.leases)

    def test_only_safe_settings_are_saved(self):
        self.rpc("save-storage", [{"dynasub-workflow-preset-v2": "{}", "dynasub-language": "vi", "api_key": "secret", "session": "secret"}])
        values = self.rpc("storage")
        self.assertEqual(set(values), {"dynasub-workflow-preset-v2", "dynasub-language"})
        self.assertNotIn("secret", self.runtime.storage_file.read_text())

    def test_media_url_is_rewritten_for_backend_interoperability(self):
        source = self.folder / "input.mp4"
        source.write_bytes(b"video")
        self.session["files"][str(source.resolve())] = "one"
        self.runtime.local.return_value = {"handle": "handle", "capability": "cap", "url": "dynasub-media://local/handle?cap=cap"}
        url = self.runtime.grant_file(self.session, str(source))
        self.runtime.request(self.session, {"path": "/api/video-ai/timeline-assets/probe", "method": "POST", "body": {"paths": [url]}})
        self.assertEqual(self.runtime.local.call_args.args[1], {"paths": ["dynasub-media://local/handle?cap=cap"]})

    def test_done_report_removes_runner_and_validates_output(self):
        source = str((self.folder / "input.mp4").resolve())
        self.session["files"][source] = "one"
        with self.assertRaises(ValueError):
            self.rpc("report", [{"status": "done", "videos": [{"path": source, "outputPath": str(self.folder / "outside.mp4")}]}])
        reply = self.rpc("report", [{"status": "done", "videos": [{"path": source, "state": "done", "progress": 100, "outputPath": str(self.output / "finished.mp4")}]}])
        self.assertTrue(reply["delivered"])
        self.assertEqual(self.runtime.relay.call_args.args[1]["runner_url"], "")
        self.assertEqual(self.runtime.relay.call_args.args[1]["videos"][0]["video_id"], "one")

    def test_lost_runner_cancels_its_backend_work(self):
        self.session.update(status="running", last_ping=0, projects={"b" * 32})
        self.runtime.cancel_lost_runners()
        self.runtime.local.assert_called_once_with("/api/video-ai/projects/" + "b" * 32 + "/cancel", {}, "POST")
        self.assertEqual(self.runtime.relay.call_args.args[1]["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
