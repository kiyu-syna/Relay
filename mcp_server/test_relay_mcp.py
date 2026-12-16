from __future__ import annotations

import unittest
from unittest.mock import patch

from mcp_server import relay_mcp


def _call(name: str, **arguments) -> dict:
    return relay_mcp.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    )["result"]


class PublishGuardTests(unittest.TestCase):
    VIDEO = {"file_path": "a.mp4", "caption": "x", "targets": [{"profile_id": "1", "platforms": ["tiktok"]}]}

    def test_nothing_goes_out_without_confirmation(self):
        job = {"profile_id": "1", "video_id": "v"}
        calls = [
            ("add_video", {**self.VIDEO, "mode": "now"}),
            ("add_video", {**self.VIDEO, "mode": "schedule", "scheduled_at": "2027-01-05T17:00:00+07:00"}),
            ("schedule", {**job, "publish_now": True}),
            ("retry", job),
        ]
        with patch.object(relay_mcp, "api") as api:
            for name, arguments in calls:
                self.assertTrue(_call(name, **arguments)["isError"], name)
        api.assert_not_called()

    def test_new_video_is_a_draft_by_default(self):
        with patch.object(relay_mcp, "api", return_value={"ok": True, "jobs": []}) as api:
            self.assertFalse(_call("add_video", **self.VIDEO)["isError"])
        payload = api.call_args.args[2]
        self.assertTrue(payload["hold_unscheduled"])
        self.assertEqual(payload["items"][0]["scheduled_at"], "")


class BackendLifetimeTests(unittest.TestCase):
    def test_starts_relay_only_when_it_is_not_running(self):
        with patch.object(relay_mcp, "_request", side_effect=[relay_mcp.NotRunning("x"), {"ok": 1}]), \
                patch.object(relay_mcp, "start_backend") as start:
            self.assertEqual(relay_mcp.api("GET", "/x"), {"ok": 1})
        start.assert_called_once()

    def test_a_request_that_got_no_answer_is_not_sent_twice(self):
        with patch.object(relay_mcp, "_request", side_effect=relay_mcp.ToolError("timeout")) as request, \
                patch.object(relay_mcp, "start_backend") as start:
            with self.assertRaises(relay_mcp.ToolError):
                relay_mcp.api("POST", "/x", {})
        request.assert_called_once()
        start.assert_not_called()

    def test_relay_stays_up_only_while_something_is_about_to_publish(self):
        later = "2999-01-01T00:00:00+07:00"
        self.assertFalse(relay_mcp.has_work([{"status": "unscheduled"}, {"status": "pending", "scheduled_at": later}]))
        self.assertTrue(relay_mcp.has_work([{"status": "uploading"}]))
        self.assertTrue(relay_mcp.has_work([{"status": "pending", "scheduled_at": "2000-01-01T00:00:00+07:00"}]))


class TranslationTests(unittest.TestCase):
    CLAIM = {"profile_id": "1", "video_id": "v", "request_id": "r", "output_dir": "nowhere"}

    def setUp(self):
        import threading

        relay_mcp._claim = {**self.CLAIM, "stop": threading.Event()}
        self.addCleanup(relay_mcp._release)

    def test_a_result_is_not_handed_over_without_confirmation(self):
        with patch.object(relay_mcp, "api") as api:
            self.assertTrue(_call("finish_translation", output_path=__file__)["isError"])
        api.assert_not_called()

    def test_a_failure_needs_no_confirmation(self):
        with patch.object(relay_mcp, "api", return_value={}) as api:
            self.assertFalse(_call("finish_translation", error="DynaCut hết số dư")["isError"])
        self.assertEqual(api.call_args.args[1], "/api/processing/fail")
        self.assertIsNone(relay_mcp._claim)

    def test_a_cancelled_video_is_reported_to_the_agent(self):
        relay_mcp._claim["cancelled"] = True
        with patch.object(relay_mcp, "api") as api:
            self.assertTrue(_call("translation_progress", progress=5)["isError"])
        api.assert_not_called()


    def test_turning_auto_translate_on_keeps_the_rest_of_the_profile(self):
        sent = []

        def fake(method, path, body=None):
            sent.append((method, path, body))
            if method == "GET":
                return {"profile": {"id": "1", "name": "Khach"}}
            return body

        with patch.object(relay_mcp, "api", side_effect=fake):
            self.assertFalse(_call("set_auto_translate", profile_id="1", enabled=True, confirm_publish=True)["isError"])
        saved = sent[-1][2]["profile"]
        self.assertEqual((saved["name"], saved["processing"]["enabled"]), ("Khach", True))


if __name__ == "__main__":
    unittest.main()
