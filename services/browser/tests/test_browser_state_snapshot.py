import unittest
from unittest.mock import Mock, patch

from services.browser import browser_state_snapshot as module


class BrowserStateSnapshotTests(unittest.TestCase):
    def test_reports_tabs_and_dns_without_a_profile(self):
        page = Mock()
        page.url = "about:blank"
        tab = Mock()
        tab.url = "about:blank"
        tab.is_closed.return_value = False
        page.context.pages = [tab]

        with patch.object(module.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("1.2.3.4", 443))]):
            result = module.snapshot_browser_state(page=page, url="https://www.facebook.com/me")

        self.assertEqual(result["tabs"], [{"url": "about:blank", "closed": False}])
        self.assertEqual(result["dns"]["addresses"], ["1.2.3.4"])
        self.assertTrue(result["dns"]["ok"])

    def test_a_failing_part_never_raises(self):
        page = Mock()
        page.context.pages = Mock(side_effect=RuntimeError("closed"))

        with patch.object(module.socket, "getaddrinfo", side_effect=OSError("no dns")):
            result = module.snapshot_browser_state(page=page, url="https://x.test")

        self.assertFalse(result["dns"]["ok"])

    def test_log_writes_one_warning_line(self):
        with patch.object(module.logger, "warning") as warn:
            module.log_browser_state("Facebook: lần mở đầu quá hạn", page=None)

        warn.assert_called_once()
        self.assertIn("[Chẩn đoán trình duyệt]", warn.call_args.args[0])


if __name__ == "__main__":
    unittest.main()


class ThreadStackTests(unittest.TestCase):
    def test_other_threads_are_listed_with_where_they_wait(self):
        import threading

        release = threading.Event()
        started = threading.Event()

        def wait_here():
            started.set()
            release.wait(5)

        thread = threading.Thread(target=wait_here, name="probe-thread", daemon=True)
        thread.start()
        started.wait(2)
        try:
            stacks = module._thread_stacks()
        finally:
            release.set()
            thread.join(2)

        matching = [value for key, value in stacks.items() if key.startswith("probe-thread#")]
        self.assertEqual(len(matching), 1)
        self.assertTrue(any("wait_here" in line for line in matching[0]))


class ChromeProbeTests(unittest.TestCase):
    def test_reports_loaded_when_chrome_opens_the_page(self):
        responses = {
            "/json/new?https://example.com": {"id": "T1"},
            "/json/list": [{"id": "T1", "url": "https://example.com/", "title": "Example Domain"}],
        }

        def fake_urlopen(request, timeout=3):
            path = (request.full_url if hasattr(request, "full_url") else request).split("127.0.0.1:1234", 1)[1]
            body = responses.get(path, None)
            handle = unittest.mock.MagicMock()
            handle.read.return_value = __import__("json").dumps(body).encode()
            return handle

        with unittest.mock.patch.object(module, "_devtools_port", return_value="1234"), unittest.mock.patch.object(
            module.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            result = module._chrome_probe({"id": "3"}, wait_seconds=2)

        self.assertTrue(result["loaded"])

    def test_reports_not_loaded_when_the_tab_stays_blank(self):
        responses = {
            "/json/new?https://example.com": {"id": "T1"},
            "/json/list": [{"id": "T1", "url": "about:blank", "title": ""}],
        }

        def fake_urlopen(request, timeout=3):
            path = (request.full_url if hasattr(request, "full_url") else request).split("127.0.0.1:1234", 1)[1]
            handle = unittest.mock.MagicMock()
            handle.read.return_value = __import__("json").dumps(responses.get(path)).encode()
            return handle

        with unittest.mock.patch.object(module, "_devtools_port", return_value="1234"), unittest.mock.patch.object(
            module.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            result = module._chrome_probe({"id": "3"}, wait_seconds=0.6)

        self.assertFalse(result["loaded"])

    def test_probe_reports_where_the_tab_ended_up(self):
        responses = {
            "/json/new?https://www.facebook.com/me": {"id": "T1"},
            "/json/list": [{"id": "T1", "url": "chrome-error://chromewebdata/", "title": "facebook.com"}],
        }

        def fake_urlopen(request, timeout=3):
            path = (request.full_url if hasattr(request, "full_url") else request).split("127.0.0.1:1234", 1)[1]
            handle = unittest.mock.MagicMock()
            handle.read.return_value = __import__("json").dumps(responses.get(path)).encode()
            return handle

        with unittest.mock.patch.object(module, "_devtools_port", return_value="1234"), unittest.mock.patch.object(
            module.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            result = module._chrome_probe({"id": "3"}, "https://www.facebook.com/me", wait_seconds=1)

        self.assertEqual(result["url"], "chrome-error://chromewebdata/")

    def test_the_neutral_site_is_only_probed_when_the_target_did_not_load(self):
        with unittest.mock.patch.object(
            module, "_chrome_probe", side_effect=[{"loaded": False}, {"loaded": True}]
        ) as probe:
            result = module._probes({"id": "3"}, "https://www.facebook.com/me")

        self.assertEqual(set(result), {"target", "control"})
        self.assertEqual(probe.call_count, 2)
        with unittest.mock.patch.object(module, "_chrome_probe", return_value={"loaded": True}) as probe:
            self.assertEqual(set(module._probes({"id": "3"}, "https://www.facebook.com/me")), {"target"})
        probe.assert_called_once()
