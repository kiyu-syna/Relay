import base64
import contextlib
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import desktop_backend.api as desktop_api
from application.tracking.profile_management_service import ProfileManagementService
from application.workflows.video_job_store import PLATFORMS


class DesktopBackendStartupTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless((Path(desktop_api.PROJECT_ROOT) / "extensions" / "relay_douyin").is_dir(), "the browser extension is not in the public repository")
    def test_extension_id_matches_manifest_public_key(self):
        manifest_path = (
            Path(desktop_api.PROJECT_ROOT)
            / "extensions"
            / "relay_douyin"
            / "manifest.json"
        )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        digest = hashlib.sha256(base64.b64decode(manifest["key"])).digest()[:16]
        extension_id = "".join(
            chr(ord("a") + half_byte)
            for byte in digest
            for half_byte in (byte >> 4, byte & 0x0F)
        )

        self.assertEqual(extension_id, desktop_api.DYNA_EXTENSION_ID)
        douyin_scripts = [
            entry
            for entry in manifest["content_scripts"]
            if "*://*.douyin.com/*" in entry.get("matches", [])
        ]
        main_world = next(entry for entry in douyin_scripts if entry.get("world") == "MAIN")
        isolated_world = next(
            entry
            for entry in douyin_scripts
            if "content/dyna-original-integration.js" in entry.get("js", [])
        )
        self.assertIn("content/dyna-original-button-bridge.js", main_world["js"])
        self.assertNotEqual(isolated_world.get("world"), "MAIN")
        self.assertIn("content/dyna-batch-selection.js", isolated_world["js"])
        self.assertIn("content/dyna-batch-selection.css", isolated_world["css"])

    async def test_ready_signal_is_emitted_after_uvicorn_starts(self):
        server = object.__new__(desktop_api._ReadyServer)
        server._ready_line = "DYNA_API_READY test"
        server._token = ""
        server.config = Mock(host="127.0.0.1", port=1)
        events = []

        async def fake_startup(instance, sockets=None):
            events.append("listening")
            instance.started = True

        # The real link file belongs to the app that is running.
        with patch.object(desktop_api.uvicorn.Server, "startup", fake_startup), patch.object(desktop_api.link_file, "write_link"):
            with patch("builtins.print", side_effect=lambda *_args, **_kwargs: events.append("ready")):
                await server.startup(sockets=[])

        self.assertEqual(events, ["listening", "ready"])


class DesktopApiTests(unittest.TestCase):
    def setUp(self):
        self.profile_temp = tempfile.TemporaryDirectory()
        self.profile_dir = Path(self.profile_temp.name) / "profiles"
        self.state_dir = Path(self.profile_temp.name) / "state"
        self.profile_service = ProfileManagementService(self.profile_dir, self.state_dir)
        self.job_store = Mock()
        self.job_store.list_jobs.return_value = []
        self.runtime = Mock()
        self.runtime.active_profile_ids.return_value = set()
        self.runtime.snapshot.return_value = {
            "profiles": {},
            "active_profile_ids": [],
        }
        self.test_uploads = Mock()
        self.test_uploads.snapshot.return_value = {}
        self.extension_uploads = Mock()
        self.extension_uploads.list_profiles.return_value = []
        self.manual_publish = Mock()
        self.manual_publish.list_profiles.return_value = []
        self.manual_publish.list_jobs.return_value = {"jobs": [], "total": 0}
        self.manual_publish.readiness_snapshot.return_value = {
            "checks": [],
            "checking": False,
            "checking_profiles": [],
        }
        self.douyin_selections = Mock()
        self.douyin_selections.active.return_value = None
        self.local_profiles = Mock()
        self.local_profiles.snapshot.return_value = {}
        self.assistant = Mock()
        self.assistant.generate_caption.return_value = {
            "caption": "Mô tả AI riêng #game",
            "provider": "gemini",
            "model": "gemini-test",
        }
        self.client = TestClient(
            desktop_api.create_app(
                "test-token",
                job_store=self.job_store,
                runtime=self.runtime,
                profile_service=self.profile_service,
                test_upload_service=self.test_uploads,
                extension_upload_service=self.extension_uploads,
                manual_publish_service=self.manual_publish,
                douyin_selection_service=self.douyin_selections,
                local_profile_setup_service=self.local_profiles,
                ai_assistant_service=self.assistant,
            )
        )
        self.headers = {"X-Dyna-Token": "test-token"}
        self.extension_headers = {
            "X-Dyna-Extension-Id": desktop_api.DYNA_EXTENSION_ID,
            "Origin": desktop_api.DYNA_EXTENSION_ORIGIN,
        }

    def tearDown(self):
        self.profile_temp.cleanup()

    # -- videos dropped on the publish list reach the backend as raw bytes --------------------

    @contextlib.contextmanager
    def media_dir(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {"RELAY_MEDIA_DIR": folder}):
            yield Path(folder).resolve()

    def upload_cover(self, name, body, token="test-token"):
        return self.client.post(
            "/api/local-media/upload-cover",
            params={"name": name, "access_token": token},
            content=body,
            headers={"Content-Type": "application/octet-stream"},
        )

    def test_dropped_cover_is_kept_only_when_it_is_a_real_image(self):
        import io
        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGB", (8, 8), "red").save(buffer, "PNG")
        with self.media_dir() as folder:
            good = self.upload_cover("bia.png", buffer.getvalue())
            self.assertEqual(good.status_code, 200)
            self.assertTrue(Path(good.json()["path"]).is_file())
            self.assertTrue(str(Path(good.json()["path"])).startswith(str(folder)))
            self.assertEqual(self.upload_cover("fake.png", b"not an image at all").status_code, 400)
            self.assertEqual(self.upload_cover("bia.gif", buffer.getvalue()).status_code, 415)
            self.assertEqual(self.upload_cover("bia.png", buffer.getvalue(), token="wrong").status_code, 401)

    def upload(self, name, body=b"video-bytes", token="test-token"):
        return self.client.post(
            "/api/local-media/upload",
            params={"name": name, "access_token": token},
            content=body,
            headers={"Content-Type": "application/octet-stream"},
        )

    def test_dropped_video_is_stored_and_its_path_returned(self):
        with self.media_dir() as folder:
            response = self.upload("clip one.mp4", b"a" * 5000)

            self.assertEqual(response.status_code, 200)
            stored = Path(response.json()["path"])
            self.assertEqual(stored.read_bytes(), b"a" * 5000)
            self.assertEqual(stored.parent, folder / "media" / "dropped")
            self.assertEqual(response.json()["bytes"], 5000)

    def test_dropping_the_same_name_twice_keeps_both(self):
        with self.media_dir():
            first = self.upload("clip.mp4", b"1").json()["path"]
            second = self.upload("clip.mp4", b"2").json()["path"]

            self.assertNotEqual(first, second)
            self.assertEqual(Path(first).read_bytes(), b"1")
            self.assertEqual(Path(second).read_bytes(), b"2")

    def test_dropped_video_upload_needs_the_app_token(self):
        with self.media_dir():
            self.assertEqual(self.upload("clip.mp4", token="wrong").status_code, 401)
            self.assertEqual(self.upload("clip.mp4", token="").status_code, 401)

    def test_dropped_upload_takes_only_videos_and_drops_folders_from_the_name(self):
        with self.media_dir() as folder:
            self.assertEqual(self.upload("notes.txt").status_code, 415)
            self.assertEqual(self.upload("movie.exe").status_code, 415)
            self.assertEqual(self.upload("empty.mp4", b"").status_code, 400)

            response = self.upload(r"..\..\outside\clip.mp4")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(Path(response.json()["path"]).name, "clip.mp4")
            self.assertFalse((folder.parent / "outside").exists())

    def test_a_refused_upload_leaves_nothing_behind(self):
        with self.media_dir() as folder, patch("services.media_ingest.dropped_upload.MAX_DROPPED_BYTES", 10):
            self.assertEqual(self.upload("big.mp4", b"x" * 50).status_code, 413)
            self.assertEqual(list((folder / "media" / "dropped").glob("*")), [])

    def test_the_app_window_may_call_the_upload_but_other_sites_may_not(self):
        asked = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "Content-Type"}
        for origin in ("http://tauri.localhost", "http://127.0.0.1:5174"):
            allowed = self.client.options("/api/local-media/upload", headers={"Origin": origin, **asked})
            self.assertEqual(allowed.headers.get("access-control-allow-origin"), origin)
        refused = self.client.options("/api/local-media/upload", headers={"Origin": "https://evil.example", **asked})
        self.assertNotIn("access-control-allow-origin", refused.headers)

    def test_api_requires_private_token(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 401)

    def test_discovery_keyword_uses_google_translation_for_vietnamese(self):
        with patch("desktop_backend.routers.discovery.translate_one", return_value="搜索关键词： 足球") as translate:
            response = self.client.post(
                "/api/discovery/translate-keyword",
                json={"keyword": "bóng đá"},
                headers=self.headers,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"keyword": "足球"})
        translate.assert_called_once_with("Từ khóa tìm kiếm: bóng đá", "zh-CN")

    def test_discovery_keyword_keeps_chinese_without_translation(self):
        with patch("desktop_backend.routers.discovery.translate_one") as translate:
            response = self.client.post(
                "/api/discovery/translate-keyword",
                json={"keyword": "足球"},
                headers=self.headers,
            )
        self.assertEqual(response.json(), {"keyword": "足球"})
        translate.assert_not_called()

    def test_health_reports_ready_backend(self):
        response = self.client.get("/api/health", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])

    def test_assistant_generates_caption_with_the_same_dyna_ai_service(self):
        response = self.client.post(
            "/api/assistant/captions/generate",
            headers=self.headers,
            json={
                "original_description": "Mô tả gốc #game",
                "instruction": "Viết vui vẻ và giữ hashtag",
                "video_label": "76620001",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["caption"], "Mô tả AI riêng #game")
        self.assistant.generate_caption.assert_called_once_with(
            original_description="Mô tả gốc #game",
            instruction="Viết vui vẻ và giữ hashtag",
            video_label="76620001",
        )

    def test_publisher_queue_uses_the_listed_download_path_without_loading_each_job(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "clip.mp4"
            video.write_bytes(b"fake-video-bytes")
            self.manual_publish.list_jobs.return_value = {
                "jobs": [
                    {"profile_id": "2", "video_id": "local-1", "download_path": str(video)},
                    {"profile_id": "2", "video_id": "local-2", "download_path": ""},
                ],
                "total": 2,
            }
            response = self.client.get("/api/publisher/jobs", headers=self.headers)

        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["media_available"] for row in response.json()["jobs"]], [True, False])
        self.job_store.get_job.assert_not_called()

    def test_downloaded_video_has_a_cover_and_plays_with_a_query_token(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "clip.mp4"
            video.write_bytes(b"fake-video-bytes")
            cover = Path(directory) / "cover.jpg"
            cover.write_bytes(b"fake-jpeg")
            self.job_store.get_job.return_value = {"download_path": str(video)}
            self.job_store.list_jobs.return_value = [
                {"profile_id": "3", "video_id": "123", "status": "completed", "download_path": str(video)},
                {"profile_id": "3", "video_id": "456", "status": "detected", "download_path": ""},
            ]
            self.job_store.get_job.side_effect = lambda profile_id, video_id: (
                {"download_path": str(video)} if video_id == "123" else {"download_path": ""}
            )

            listed = self.client.get("/api/jobs", headers=self.headers).json()["jobs"]
            availability = {row["video_id"]: row["media_available"] for row in listed}
            self.assertEqual(availability, {"123": True, "456": False})

            with patch("desktop_backend.routers.jobs.thumbnail_for", return_value=cover):
                thumb = self.client.get("/api/jobs/media/3/123/thumbnail?access_token=test-token")
            self.assertEqual(thumb.status_code, 200)
            self.assertEqual(thumb.content, b"fake-jpeg")
            self.assertEqual(thumb.headers["content-type"], "image/jpeg")

            played = self.client.get("/api/jobs/media/3/123/video?access_token=test-token")
            self.assertEqual(played.status_code, 200)
            self.assertEqual(played.content, b"fake-video-bytes")

            self.assertEqual(
                self.client.get("/api/jobs/media/3/123/video").status_code, 401
            )
            self.assertEqual(
                self.client.get("/api/jobs/media/3/123/video?access_token=wrong").status_code, 401
            )
            self.assertEqual(
                self.client.get("/api/jobs/media/3/456/video?access_token=test-token").status_code, 404
            )
            self.assertEqual(
                self.client.get("/api/jobs/media/3/..%2F123/video?access_token=test-token").status_code, 404
            )

    @patch.object(desktop_api, "_apply_runtime_settings")
    @patch.object(desktop_api, "_atomic_json_write")
    @patch.object(desktop_api.config, "load_settings", return_value={"UI_LANGUAGE": "vi"})
    def test_settings_accept_simplified_chinese_language(
        self,
        _load_settings,
        atomic_write,
        _apply_runtime_settings,
    ):
        response = self.client.put(
            "/api/settings",
            headers=self.headers,
            json={"settings": {"UI_LANGUAGE": "zh"}},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["settings"]["UI_LANGUAGE"], "zh")
        self.assertEqual(atomic_write.call_args.args[1]["UI_LANGUAGE"], "zh")

    @patch.object(desktop_api, "_apply_runtime_settings")
    @patch.object(desktop_api, "_atomic_json_write")
    @patch.object(desktop_api.config, "load_settings", return_value={"UI_LANGUAGE": "vi"})
    def test_settings_accept_traditional_chinese_language(
        self,
        _load_settings,
        atomic_write,
        _apply_runtime_settings,
    ):
        response = self.client.put(
            "/api/settings",
            headers=self.headers,
            json={"settings": {"UI_LANGUAGE": "zh-TW"}},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["settings"]["UI_LANGUAGE"], "zh-TW")
        self.assertEqual(atomic_write.call_args.args[1]["UI_LANGUAGE"], "zh-TW")

    def test_login_check_settings_are_saved_and_validated(self):
        with patch.object(desktop_api.config, "load_settings", return_value={}), patch.object(desktop_api, "_atomic_json_write") as write, patch.object(desktop_api, "_apply_runtime_settings") as apply:
            values = {"LOGIN_CHECK_ENABLED": False, "LOGIN_CHECK_INTERVAL_MINUTES": 120, "BROWSER_HEADLESS": True}
            response = self.client.put("/api/settings", headers=self.headers, json={"settings": values})
            self.assertEqual(response.status_code, 200)
            for key, value in values.items():
                self.assertEqual(response.json()["settings"][key], value)
                self.assertEqual(write.call_args.args[1][key], value)
                self.assertEqual(apply.call_args.args[0][key], value)
            write.reset_mock()
            for invalid in (0, 4, 1441, 5.5, True, "30", None):
                bad = self.client.put("/api/settings", headers=self.headers, json={"settings": {"LOGIN_CHECK_INTERVAL_MINUTES": invalid}})
                self.assertEqual(bad.status_code, 400)
            for invalid in ("false", 0, None):
                bad = self.client.put("/api/settings", headers=self.headers, json={"settings": {"LOGIN_CHECK_ENABLED": invalid}})
                self.assertEqual(bad.status_code, 400)
                bad_mode = self.client.put("/api/settings", headers=self.headers, json={"settings": {"BROWSER_HEADLESS": invalid}})
                self.assertEqual(bad_mode.status_code, 400)
            write.assert_not_called()

    def test_settings_reject_unknown_language(self):
        with patch.object(desktop_api.config, "load_settings", return_value={"UI_LANGUAGE": "vi"}):
            response = self.client.put(
                "/api/settings",
                headers=self.headers,
                json={"settings": {"UI_LANGUAGE": "fr"}},
            )

        self.assertEqual(response.status_code, 400)

    def test_logs_api_returns_structured_profile_entries(self):
        log_file = self.state_dir / "test-system.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_file.write_text(
            "2026-07-18 14:15:16 | WARNING | [Profile 1] Cần kiểm tra đăng nhập\n",
            encoding="utf-8",
        )
        self.profile_service.create("1", "Kênh thử nghiệm")

        with patch.object(desktop_api, "LOG_FILE", log_file):
            response = self.client.get("/api/logs?limit=100", headers=self.headers)

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["entries"][0]["profile_id"], "1")
        self.assertEqual(payload["entries"][0]["time"], "14:15:16")
        self.assertEqual(payload["profiles"][0]["name"], "Kênh thử nghiệm")

    def test_logs_api_can_reset_current_and_rotated_logs(self):
        log_file = self.state_dir / "reset-system.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_file.write_text("2026-07-18 14:15:16 | INFO | old\n", encoding="utf-8")
        Path(f"{log_file}.1").write_text(
            "2026-07-17 14:15:16 | INFO | older\n",
            encoding="utf-8",
        )

        with patch.object(desktop_api, "LOG_FILE", log_file):
            response = self.client.delete("/api/logs", headers=self.headers)
            snapshot = self.client.get("/api/logs?limit=100", headers=self.headers)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(snapshot.status_code, 200)
        self.assertEqual(snapshot.json()["total"], 0)
        self.assertFalse(Path(f"{log_file}.1").exists())

    def test_queue_delete_endpoints_delegate_to_scoped_services(self):
        self.job_store.dismiss_job.return_value = {
            "profile_id": "1",
            "video_id": "douyin-1",
        }
        self.manual_publish.delete.return_value = {
            "profile_id": "2",
            "video_id": "local-1",
        }

        tracking = self.client.post(
            "/api/jobs/delete",
            headers=self.headers,
            json={"profile_id": "1", "video_id": "douyin-1"},
        )
        publisher = self.client.post(
            "/api/publisher/jobs/delete",
            headers=self.headers,
            json={"profile_id": "2", "video_id": "local-1"},
        )

        self.assertEqual(tracking.status_code, 200)
        self.assertEqual(publisher.status_code, 200)
        self.job_store.dismiss_job.assert_called_once()
        self.manual_publish.delete.assert_called_once_with("2", "local-1")

    def test_publisher_job_can_be_rescheduled(self):
        body = {"profile_id": "1", "video_id": "9", "scheduled_at": "2026-10-20T10:00:00Z"}
        self.manual_publish.reschedule.return_value = {"status": "scheduled"}
        ok = self.client.post("/api/publisher/jobs/schedule", headers=self.headers, json=body)
        self.assertEqual(ok.status_code, 200)
        self.manual_publish.reschedule.assert_called_once_with(
            "1", "9", "2026-10-20T10:00:00Z", publish_now=False
        )
        self.manual_publish.reschedule.reset_mock()
        self.client.post(
            "/api/publisher/jobs/schedule",
            headers=self.headers,
            json={"profile_id": "1", "video_id": "9", "publish_now": True},
        )
        self.manual_publish.reschedule.assert_called_once_with("1", "9", "", publish_now=True)

        self.manual_publish.reschedule.side_effect = ValueError("Thời gian đặt lịch không hợp lệ.")
        bad = self.client.post("/api/publisher/jobs/schedule", headers=self.headers, json=body)
        self.assertEqual(bad.status_code, 409)

        self.manual_publish.reschedule.side_effect = KeyError("1:9")
        missing = self.client.post("/api/publisher/jobs/schedule", headers=self.headers, json=body)
        self.assertEqual(missing.status_code, 404)

    def test_job_caption_can_be_edited(self):
        self.job_store.update_caption.return_value = {"caption": "Mới", "status": "scheduled"}
        ok = self.client.post(
            "/api/jobs/caption",
            headers=self.headers,
            json={"profile_id": "1", "video_id": "9", "caption": "Mới"},
        )
        self.assertEqual(ok.status_code, 200)
        self.job_store.update_caption.assert_called_once_with("1", "9", "Mới")

        self.job_store.update_caption.side_effect = RuntimeError("đang đăng")
        busy = self.client.post(
            "/api/jobs/caption",
            headers=self.headers,
            json={"profile_id": "1", "video_id": "9", "caption": "x"},
        )
        self.assertEqual(busy.status_code, 409)

        self.job_store.update_caption.side_effect = KeyError("1:9")
        missing = self.client.post(
            "/api/jobs/caption",
            headers=self.headers,
            json={"profile_id": "1", "video_id": "9", "caption": "x"},
        )
        self.assertEqual(missing.status_code, 404)

    def test_queue_reset_endpoints_clear_their_respective_queues(self):
        self.job_store.dismiss_jobs.return_value = {"reset_count": 12}
        self.manual_publish.reset_jobs.return_value = {"reset_count": 4}

        tracking = self.client.post("/api/jobs/reset", headers=self.headers)
        publisher = self.client.post("/api/publisher/jobs/reset", headers=self.headers)

        self.assertEqual(tracking.status_code, 200)
        self.assertEqual(tracking.json()["reset_count"], 12)
        self.assertEqual(publisher.status_code, 200)
        self.assertEqual(publisher.json()["reset_count"], 4)
        self.job_store.dismiss_jobs.assert_called_once()
        # The tracking queue reset must never wipe scheduled Publish Center batches.
        self.assertTrue(self.job_store.dismiss_jobs.call_args.kwargs["keep_batches"])
        self.manual_publish.reset_jobs.assert_called_once_with()

    @patch.object(desktop_api, "install_browser_runtime")
    def test_browser_runtime_install_returns_managed_executable(self, install_runtime):
        runtime = Mock()
        runtime.to_dict.return_value = {
            "runtime_id": "iron-141",
            "executable_path": r"C:\Users\Tester\AppData\Local\Relay\browser-runtimes\iron-141\chrome.exe",
            "valid": True,
        }
        install_runtime.return_value = runtime

        response = self.client.post(
            "/api/browser-runtimes/install",
            headers=self.headers,
            json={"source_executable": r"C:\source\chrome.exe"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["runtime"]["runtime_id"], "iron-141")
        install_runtime.assert_called_once_with(r"C:\source\chrome.exe", runtime_id="")

    @patch.object(desktop_api, "install_patchright_chromium_runtime")
    def test_default_chromium_runtime_can_be_installed(self, install_runtime):
        runtime = Mock()
        runtime.to_dict.return_value = {
            "runtime_id": "chromium-1223",
            "executable_path": r"C:\Relay\chromium-1223\chrome.exe",
            "valid": True,
        }
        install_runtime.return_value = runtime

        for engine in ("patchright", "playwright"):
            with self.subTest(engine=engine):
                response = self.client.post(f"/api/browser-runtimes/install-{engine}", headers=self.headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["runtime"]["runtime_id"], "chromium-1223")

    def test_local_profile_setup_can_start_and_finish(self):
        self.local_profiles.start.return_value = {
            "profile_id": "2",
            "status": "starting",
            "active": True,
        }
        self.local_profiles.finish.return_value = {
            "profile_id": "2",
            "status": "closing",
            "active": True,
        }
        self.local_profiles.open_existing.return_value = {
            "profile_id": "2",
            "status": "starting",
            "active": True,
        }

        started = self.client.post(
            "/api/browser-profiles/2/initialize",
            headers=self.headers,
            json={"executable_path": ""},
        )
        finished = self.client.post(
            "/api/browser-profiles/2/finish",
            headers=self.headers,
        )
        opened = self.client.post(
            "/api/browser-profiles/2/open",
            headers=self.headers,
        )

        self.assertEqual(started.status_code, 200)
        self.assertEqual(finished.status_code, 200)
        self.assertEqual(opened.status_code, 200)
        self.local_profiles.start.assert_called_once_with("2", executable_path="", fingerprint_mode="system", language="vi")
        self.local_profiles.finish.assert_called_once_with("2")
        self.local_profiles.open_existing.assert_called_once_with("2", language="vi")

    def test_local_profile_setup_accepts_fingerprint_runtime(self):
        self.local_profiles.start.return_value = {"profile_id": "2", "status": "starting"}
        executable = "C:/Browsers/FingerprintChromium/chrome.exe"
        response = self.client.post(
            "/api/browser-profiles/2/initialize",
            headers=self.headers,
            json={"executable_path": executable, "fingerprint_mode": "fingerprint_chromium", "language": "en"},
        )
        self.assertEqual(response.status_code, 200)
        self.local_profiles.start.assert_called_once_with(
            "2", executable_path=executable, fingerprint_mode="fingerprint_chromium", language="en",
        )

    def test_open_local_profile_passes_the_browser_scan_language(self):
        self.local_profiles.open_existing.return_value = {"profile_id": "2", "status": "starting"}
        response = self.client.post(
            "/api/browser-profiles/2/open", headers=self.headers, json={"language": "zh"},
        )
        self.assertEqual(response.status_code, 200)
        self.local_profiles.open_existing.assert_called_once_with("2", language="zh")

    def test_local_profile_check_can_repair_stale_locks(self):
        self.local_profiles.check.return_value = {
            "profile_id": "2",
            "status": "recovered",
            "code": "stale_locks_repaired",
            "ready": True,
            "message": "Đã cách ly 1 file khóa cũ; Profile sẵn sàng mở.",
            "suggested_action": "Có thể mở đăng nhập hoặc chạy Profile.",
            "locks": ["SingletonLock"],
            "pids": [],
            "repaired": True,
            "recovery_path": r"C:\profiles\2\.dyna-recovery\stale-locks\test",
            "checked_at": "2026-07-18T17:00:00",
        }

        response = self.client.post(
            "/api/browser-profiles/2/check",
            headers=self.headers,
            json={"repair_stale_locks": True},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["state"]["repaired"])
        self.local_profiles.check.assert_called_once_with(
            "2",
            repair_stale_locks=True,
        )

    def test_extension_api_requires_known_extension_id(self):
        response = self.client.get("/api/extension/health")

        self.assertEqual(response.status_code, 401)

    def test_extension_health_and_profiles_do_not_require_desktop_token(self):
        self.extension_uploads.list_profiles.return_value = [
            {
                "id": "2",
                "name": "Profile 2",
                "available": True,
                "platforms": {"tiktok": True, "youtube": False, "facebook": False},
            }
        ]

        health = self.client.get("/api/extension/health", headers=self.extension_headers)
        profiles = self.client.get("/api/extension/profiles", headers=self.extension_headers)

        self.assertEqual(health.status_code, 200)
        self.assertEqual(profiles.status_code, 200)
        self.assertEqual(profiles.json()["profiles"][0]["id"], "2")

    def test_douyin_selection_can_start_in_dyna_and_complete_from_extension(self):
        selecting = {
            "id": "selection-1",
            "source_url": "https://www.douyin.com/user/source",
            "status": "selecting",
            "items": [],
            "selected_count": 0,
        }
        ready = {
            **selecting,
            "status": "ready",
            "selected_count": 1,
            "items": [{"video_id": "76620001"}],
        }
        self.douyin_selections.create.return_value = selecting
        self.douyin_selections.complete.return_value = ready

        created = self.client.post(
            "/api/publisher/douyin-selections",
            headers=self.headers,
            json={"source_url": selecting["source_url"]},
        )
        completed = self.client.post(
            "/api/extension/selections/selection-1/complete",
            headers=self.extension_headers,
            json={
                "items": [
                    {
                        "video_id": "76620001",
                        "source_url": "https://www.douyin.com/video/76620001",
                        "description": "Original caption",
                    }
                ]
            },
        )

        self.assertEqual(created.status_code, 201)
        self.assertEqual(completed.status_code, 202)
        self.assertEqual(completed.json()["session"]["selected_count"], 1)
        selected_items = self.douyin_selections.complete.call_args.args[1]
        self.assertEqual(selected_items[0]["video_id"], "76620001")

    def test_the_browser_button_saves_and_with_shift_asks_for_the_window(self):
        video = {"video_id": "7700000000000000001", "download_url": "https://v.douyin.com/a.mp4"}
        url = "/api/extension/saved"
        kept = patch.object(desktop_api.DiscoveryService, "keep_from_browser", return_value=video["video_id"])
        with kept, patch("builtins.print") as printed:
            saved = self.client.post(url, json=video, headers=self.extension_headers)
            self.assertEqual(saved.status_code, 201)
            printed.assert_not_called()
            self.client.post(url, json={**video, "translate": True}, headers=self.extension_headers)
            printed.assert_called_once_with(f"DYNA_SHOW_EDIT {video['video_id']}", flush=True)

    def test_douyin_selection_can_start_directly_from_extension(self):
        selecting = {
            "id": "selection-direct",
            "source_url": "https://www.douyin.com/user/source",
            "status": "selecting",
            "items": [],
            "selected_count": 0,
        }
        self.douyin_selections.create.return_value = selecting

        response = self.client.post(
            "/api/extension/selections",
            headers=self.extension_headers,
            json={"source_url": selecting["source_url"]},
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["session"]["id"], "selection-direct")
        self.douyin_selections.create.assert_called_once_with(selecting["source_url"])

    def test_douyin_selection_publish_keeps_the_user_batch_name(self):
        self.douyin_selections.submit.return_value = {
            "id": "selection-1",
            "status": "preparing",
            "batch_name": "Lô Ma Chao buổi tối",
        }

        response = self.client.post(
            "/api/publisher/douyin-selections/selection-1/publish",
            headers=self.headers,
            json={
                "batch_name": "Lô Ma Chao buổi tối",
                "items": [
                    {
                        "video_id": "76620001",
                        "caption": "Mô tả riêng #game",
                        "scheduled_at": "",
                    }
                ],
                "targets": [{"profile_id": "2", "platforms": ["tiktok"]}],
            },
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(
            self.douyin_selections.submit.call_args.kwargs["batch_name"],
            "Lô Ma Chao buổi tối",
        )

    def test_extension_cors_preflight_allows_known_origin(self):
        response = self.client.options(
            "/api/extension/health",
            headers={
                "Origin": desktop_api.DYNA_EXTENSION_ORIGIN,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "X-Dyna-Extension-Id",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers.get("access-control-allow-origin"),
            desktop_api.DYNA_EXTENSION_ORIGIN,
        )

    def test_extension_rejects_unknown_origin(self):
        response = self.client.get(
            "/api/extension/health",
            headers={
                "X-Dyna-Extension-Id": desktop_api.DYNA_EXTENSION_ID,
                "Origin": "https://www.douyin.com",
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_extension_job_handoff_delegates_to_upload_service(self):
        self.extension_uploads.submit.return_value = {
            "accepted": True,
            "duplicate": False,
            "job": {"profile_id": "2", "video_id": "7662", "status": "importing"},
        }

        response = self.client.post(
            "/api/extension/jobs",
            headers=self.extension_headers,
            json={
                "profile_id": "2",
                "video_id": "7662",
                "file_path": "C:\\Users\\Tester\\Downloads\\7662.mp4",
                "source_url": "https://www.douyin.com/video/7662",
                "description": "video",
            },
        )

        self.assertEqual(response.status_code, 202)
        self.assertTrue(response.json()["accepted"])
        request = self.extension_uploads.submit.call_args.args[0]
        self.assertEqual(request.profile_id, "2")
        self.assertEqual(request.video_id, "7662")

    def test_extension_job_carries_chosen_platforms_and_caption(self):
        self.extension_uploads.submit.return_value = {"accepted": True, "duplicate": False, "job": {}}

        response = self.client.post(
            "/api/extension/jobs",
            headers=self.extension_headers,
            json={
                "profile_id": "3",
                "video_id": "7663",
                "file_path": r"C:\Users\Tester\Downloads\7663.mp4",
                "description": "tên file gốc",
                "platforms": ["tiktok", "youtube"],
                "caption": "Caption tự viết #gym",
            },
        )

        self.assertEqual(response.status_code, 202)
        request = self.extension_uploads.submit.call_args.args[0]
        self.assertEqual(request.platforms, ("tiktok", "youtube"))
        self.assertTrue(request.use_supplied_caption)
        self.assertEqual(request.description, "Caption tự viết #gym")

    def test_extension_generates_ai_caption(self):
        response = self.client.post(
            "/api/extension/captions/generate",
            headers=self.extension_headers,
            json={"original_description": "Mô tả gốc", "video_label": "7663"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["caption"], "Mô tả AI riêng #game")

    def test_publish_center_job_delegates_to_manual_service(self):
        self.manual_publish.submit.return_value = {
            "ok": True,
            "batch_id": "batch",
            "file_count": 1,
            "job_count": 1,
            "jobs": [],
        }

        response = self.client.post(
            "/api/publisher/jobs",
            headers=self.headers,
            json={
                "file_paths": [r"C:\Videos\clip.mp4"],
                "caption": "Caption local",
                "batch_name": "Lô video local",
                "targets": [{"profile_id": "2", "platforms": ["tiktok"]}],
            },
        )

        self.assertEqual(response.status_code, 202)
        publish_request = self.manual_publish.submit.call_args.args[0]
        self.assertEqual(publish_request.caption, "Caption local")
        self.assertEqual(publish_request.batch_name, "Lô video local")
        self.assertEqual(publish_request.targets[0].profile_id, "2")
        self.assertEqual(publish_request.targets[0].platforms, ("tiktok",))

    def test_publish_center_accepts_every_platform_at_once(self):
        self.manual_publish.submit.return_value = {"ok": True, "file_count": 1, "job_count": 1, "jobs": []}
        response = self.client.post(
            "/api/publisher/jobs",
            headers=self.headers,
            json={
                "items": [{"file_path": r"C:\Videos\clip.mp4", "caption": "Caption"}],
                "targets": [{"profile_id": "2", "platforms": list(PLATFORMS)}],
            },
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.manual_publish.submit.call_args.args[0].targets[0].platforms, PLATFORMS)

    def test_an_invalid_request_says_what_is_wrong_in_text(self):
        response = self.client.post(
            "/api/publisher/jobs",
            headers=self.headers,
            json={"items": [{"file_path": "secret.mp4", "caption": ""}], "targets": [{"profile_id": "2", "platforms": ["x"]}]},
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("items.0.caption", response.json()["detail"])
        self.assertNotIn("secret.mp4", response.json()["detail"])

    def test_publish_center_accepts_caption_and_schedule_per_video(self):
        self.manual_publish.submit.return_value = {
            "ok": True,
            "batch_id": "scheduled-batch",
            "file_count": 2,
            "job_count": 2,
            "scheduled_count": 1,
            "immediate_count": 1,
            "jobs": [],
        }

        response = self.client.post(
            "/api/publisher/jobs",
            headers=self.headers,
            json={
                "items": [
                    {"file_path": r"C:\Videos\a.mp4", "caption": "Caption A"},
                    {
                        "file_path": r"C:\Videos\b.mp4",
                        "caption": "Caption B",
                        "scheduled_at": "2099-01-01T02:00:00Z",
                    },
                ],
                "targets": [{"profile_id": "2", "platforms": ["youtube"]}],
            },
        )

        self.assertEqual(response.status_code, 202)
        publish_request = self.manual_publish.submit.call_args.args[0]
        self.assertEqual(publish_request.items[0].caption, "Caption A")
        self.assertEqual(publish_request.items[1].caption, "Caption B")
        self.assertEqual(publish_request.items[1].scheduled_at, "2099-01-01T02:00:00Z")

    def test_publish_center_can_start_automatic_ready_check(self):
        self.manual_publish.refresh_readiness.return_value = {
            "checks": [
                {
                    "profile_id": "2",
                    "platform": "tiktok",
                    "status": "checking",
                    "ready": False,
                    "message": "Đang kiểm tra",
                    "checked_at": "",
                    "expires_at": "",
                }
            ],
            "checking": True,
            "checking_profiles": ["2"],
        }

        response = self.client.post(
            "/api/publisher/readiness/refresh",
            headers=self.headers,
            json={
                "targets": [{"profile_id": "2", "platforms": ["tiktok", "youtube"]}],
                "force": True,
            },
        )

        self.assertEqual(response.status_code, 202)
        target = self.manual_publish.refresh_readiness.call_args.args[0][0]
        self.assertEqual(target.profile_id, "2")
        self.assertEqual(target.platforms, ("tiktok", "youtube"))
        self.assertTrue(self.manual_publish.refresh_readiness.call_args.kwargs["force"])

    @patch.object(desktop_api.config, "load_profile_configs")
    def test_profile_list_returns_operational_summary(self, load_profiles):
        load_profiles.return_value = {
            "2": {
                "id": "2",
                "name": "Profile 2",
                "enabled": True,
                "check_interval_minutes": 8,
                "douyin": {},
                "tracking_sources": [
                    {"platform": "douyin", "sec_uid": "source-a", "enabled": True},
                    {"platform": "douyin", "sec_uid": "source-b", "enabled": False},
                ],
                "tiktok": {"enabled": True},
                "youtube": {"enabled": False},
                "facebook": {"enabled": True},
            }
        }
        response = self.client.get("/api/profiles", headers=self.headers)
        profile = response.json()["profiles"][0]
        self.assertEqual(profile["source_count"], 2)
        self.assertEqual(profile["enabled_source_count"], 1)
        self.assertEqual(profile["check_interval_minutes"], 15)
        self.assertEqual(
            profile["platforms"],
            {"tiktok": True, "youtube": False, "facebook": True, "x": False, "instagram": False, "threads": False},
        )

    def test_profile_save_is_atomic_and_preserves_nested_config(self):
        response = self.client.put(
            "/api/profiles/7",
            headers=self.headers,
            json={
                "profile": {
                    "id": "7",
                    "name": "Editor",
                    "enabled": True,
                    "check_interval_minutes": 5,
                    "douyin": {},
                    "tracking_sources": [
                        {"platform": "douyin", "sec_uid": "abc", "enabled": True}
                    ],
                    "youtube": {"enabled": True, "channel_id": "channel"},
                }
            },
        )
        self.assertEqual(response.status_code, 200)
        saved = json.loads((self.profile_dir / "profile_7.json").read_text(encoding="utf-8"))
        self.assertNotIn("channel_id", saved["youtube"])
        self.assertEqual(saved["tracking_sources"][0]["sec_uid"], "abc")
        self.assertNotIn("sources", saved["douyin"])

    @patch("application.workflows.profile_worker.ProfileWorker")
    def test_profile_source_test_returns_first_four_valid_videos(self, worker_type):
        self.profile_service.create("10", "Source test")
        videos = []
        for index in range(5):
            video = Mock()
            video.aweme_id = f"video-{index}"
            video.share_url = f"https://www.tiktok.com/@jettvn/video/video-{index}"
            video.desc = "test"
            video.create_time = index
            video.like_count = 10
            video.duration_seconds = 12.0
            videos.append(video)
        monitor = Mock()
        monitor.fetch_latest_videos.return_value = videos
        worker_type.return_value._create_monitor.return_value = monitor

        response = self.client.post(
            "/api/profiles/10/sources/test",
            headers=self.headers,
            json={
                "source": {
                    "platform": "tiktok",
                    "profile_url": "https://www.tiktok.com/@jettvn",
                }
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(
            [video["video_id"] for video in response.json()["videos"]],
            ["video-0", "video-1", "video-2", "video-3"],
        )
        monitor.fetch_latest_videos.assert_called_once_with(pages_to_fetch=1)

    def test_profile_create_and_delete_use_management_service(self):
        created = self.client.post(
            "/api/profiles",
            headers=self.headers,
            json={"id": "8", "name": "New Profile"},
        )
        deleted = self.client.delete("/api/profiles/8", headers=self.headers)

        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["profile"]["name"], "New Profile")
        self.assertEqual(deleted.status_code, 200)
        self.assertFalse((self.profile_dir / "profile_8.json").exists())

    def test_active_profile_cannot_be_deleted(self):
        self.profile_service.create("9", "Active")
        self.runtime.active_profile_ids.return_value = {"9"}

        response = self.client.delete("/api/profiles/9", headers=self.headers)

        self.assertEqual(response.status_code, 409)

    def test_runtime_snapshot_comes_from_shared_service(self):
        self.runtime.snapshot.return_value = {
            "profiles": {"2": {"profile_id": "2", "status": "running", "active": True}},
            "active_profile_ids": ["2"],
        }

        response = self.client.get("/api/runtime", headers=self.headers)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["active_profile_ids"], ["2"])

    def test_start_and_stop_profile_delegate_to_runtime(self):
        self.runtime.start_profile.return_value = {
            "profile_id": "2",
            "status": "starting",
            "active": True,
        }
        self.runtime.stop_profile.return_value = {
            "profile_id": "2",
            "status": "stopping",
            "active": True,
        }

        started = self.client.post("/api/runtime/profiles/2/start", headers=self.headers)
        stopped = self.client.post("/api/runtime/profiles/2/stop", headers=self.headers)

        self.assertEqual(started.status_code, 200)
        self.assertEqual(started.json()["state"]["status"], "starting")
        self.assertEqual(stopped.status_code, 200)
        self.assertEqual(stopped.json()["state"]["status"], "stopping")
        self.runtime.start_profile.assert_called_once_with("2")
        self.runtime.stop_profile.assert_called_once_with("2")

    def test_start_missing_profile_returns_not_found(self):
        self.runtime.start_profile.side_effect = FileNotFoundError("missing")

        response = self.client.post("/api/runtime/profiles/404/start", headers=self.headers)

        self.assertEqual(response.status_code, 404)

    def test_shutdown_delegates_to_runtime_cleanup(self):
        self.runtime.shutdown.return_value = {
            "stopped": ["2"],
            "profiles": {},
            "active_profile_ids": [],
        }

        response = self.client.post("/api/runtime/shutdown", headers=self.headers)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["stopped"], ["2"])
        self.runtime.shutdown.assert_called_once_with()

    def test_test_upload_requires_explicit_confirmation(self):
        response = self.client.post(
            "/api/runtime/profiles/2/test-upload",
            headers=self.headers,
            json={"confirmed": False},
        )

        self.assertEqual(response.status_code, 400)
        self.test_uploads.start.assert_not_called()

    def test_test_upload_is_blocked_while_profile_is_running(self):
        self.runtime.active_profile_ids.return_value = {"2"}

        response = self.client.post(
            "/api/runtime/profiles/2/test-upload",
            headers=self.headers,
            json={"confirmed": True},
        )

        self.assertEqual(response.status_code, 409)
        self.test_uploads.start.assert_not_called()

    def test_confirmed_test_upload_delegates_to_background_service(self):
        self.test_uploads.start.return_value = {
            "profile_id": "2",
            "active": True,
            "status": "starting",
        }

        response = self.client.post(
            "/api/runtime/profiles/2/test-upload",
            headers=self.headers,
            json={"confirmed": True},
        )

        self.assertEqual(response.status_code, 202)
        self.assertTrue(response.json()["state"]["active"])
        self.test_uploads.start.assert_called_once_with("2")


if __name__ == "__main__":
    unittest.main()
