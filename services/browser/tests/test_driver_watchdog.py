import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from services.browser import driver_watchdog
from services.browser.driver_watchdog import DriverExited, DriverWatchdog


def fake_playwright(returncode=None):
    process = SimpleNamespace(returncode=returncode)
    playwright = SimpleNamespace(
        _impl_obj=SimpleNamespace(_connection=SimpleNamespace(_transport=SimpleNamespace(_proc=process)))
    )
    return playwright, process


class SpinningTask(threading.Thread):
    """Stands in for an upload stuck in Playwright's spin, with a broad `except Exception` like the uploaders have."""

    def __init__(self, dog, playwright):
        super().__init__(daemon=True)
        self.dog = dog
        self.playwright = playwright
        self.registered = threading.Event()
        self.outcome = "running"
        self.token = None

    def run(self):
        self.token = self.dog.register(self.playwright, "tiktok")
        self.registered.set()
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    for _ in range(1000):
                        pass
                except Exception:
                    pass
            self.outcome = "timed out"
        except DriverExited:
            self.outcome = "interrupted"
        finally:
            self.dog.unregister(self.token)


class DriverWatchdogTests(unittest.TestCase):
    def start(self, returncode=None):
        dog = DriverWatchdog(poll_seconds=0.05)
        playwright, process = fake_playwright(returncode)
        task = SpinningTask(dog, playwright)
        task.start()
        self.assertTrue(task.registered.wait(2))
        return dog, task, process

    def test_a_task_whose_driver_exited_is_freed(self):
        dog, task, process = self.start()
        time.sleep(0.2)
        self.assertEqual(task.outcome, "running", "a living driver is left alone")
        process.returncode = 1
        task.join(5)
        self.assertEqual(task.outcome, "interrupted")
        self.assertIsNone(dog._entries.get(task.token))

    def test_check_counts_only_dead_drivers(self):
        # A long poll interval so only the explicit checks below act.
        dog = DriverWatchdog(poll_seconds=60)
        playwright, process = fake_playwright()
        task = SpinningTask(dog, playwright)
        task.start()
        self.assertTrue(task.registered.wait(2))
        time.sleep(0.1)
        self.assertEqual(dog.check(), 0)
        process.returncode = 1
        self.assertEqual(dog.check(), 1)
        task.join(5)
        self.assertEqual(task.outcome, "interrupted")

    def test_a_finished_task_is_not_interrupted_later(self):
        dog = DriverWatchdog(poll_seconds=0.05, inject=lambda thread_id: self.fail("must not inject"))
        playwright, process = fake_playwright()
        token = dog.register(playwright, "x")
        dog.unregister(token)
        process.returncode = 1
        self.assertEqual(dog.check(), 0)

    def test_unregister_during_diagnostics_skips_the_stale_interrupt(self):
        injected = []
        dog = DriverWatchdog(poll_seconds=60, inject=lambda thread_id: injected.append(thread_id) or True)
        dog._thread = threading.current_thread()  # no background round: only the explicit check below acts
        playwright, process = fake_playwright()
        token = dog.register(playwright, "x")
        with patch("services.integrations.diagnostic_artifact_service.record_browser_diagnostic",
                   side_effect=lambda **_: dog.unregister(token)):
            process.returncode = 1
            self.assertEqual(dog.check(), 0)
        self.assertEqual(injected, [])

    def test_a_playwright_without_a_process_is_ignored(self):
        self.assertIsNone(DriverWatchdog().register(SimpleNamespace(), "x"))

    def test_it_is_not_an_exception(self):
        self.assertFalse(issubclass(DriverExited, Exception))

    def test_driver_stderr_goes_to_a_file(self):
        from patchright._impl import _transport

        original = _transport._get_stderr_fileno
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = driver_watchdog.install_driver_log(Path(folder))
                self.assertEqual(path, Path(folder) / driver_watchdog.LOG_NAME)
                self.assertNotEqual(_transport._get_stderr_fileno(), original())
                _transport._relay_driver_log.close()
        finally:
            _transport._get_stderr_fileno = original


if __name__ == "__main__":
    unittest.main()
