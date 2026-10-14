import threading
import time
import unittest

from services.browser import shared_browser_pump


class SharedBrowserPumpTests(unittest.TestCase):
    def test_sleep_without_a_pump_just_sleeps(self):
        started = time.monotonic()
        shared_browser_pump.sleep(0.05)
        self.assertGreaterEqual(time.monotonic() - started, 0.04)

    def test_sleep_waits_through_the_registered_pump(self):
        calls = []
        shared_browser_pump.register(lambda ms: (calls.append(ms), time.sleep(ms / 1000)))
        try:
            shared_browser_pump.sleep(0.7)
        finally:
            shared_browser_pump.unregister()

        self.assertGreaterEqual(len(calls), 2)
        self.assertLessEqual(max(calls), 300)

    def test_sleep_falls_back_when_the_pump_fails(self):
        def broken(_ms):
            raise RuntimeError("no page")

        shared_browser_pump.register(broken)
        try:
            started = time.monotonic()
            shared_browser_pump.sleep(0.1)
            self.assertGreaterEqual(time.monotonic() - started, 0.09)
        finally:
            shared_browser_pump.unregister()

    def test_wait_event_pumps_until_timeout_or_event(self):
        calls = []
        event = threading.Event()
        shared_browser_pump.register(lambda ms: (calls.append(ms), time.sleep(ms / 1000)))
        try:
            self.assertFalse(shared_browser_pump.wait_event(event, 0.4))
            self.assertGreaterEqual(len(calls), 1)
            threading.Timer(0.2, event.set).start()
            started = time.monotonic()
            self.assertTrue(shared_browser_pump.wait_event(event, 5))
            self.assertLess(time.monotonic() - started, 2)
        finally:
            shared_browser_pump.unregister()

    def test_wait_event_without_a_pump_behaves_like_event_wait(self):
        event = threading.Event()
        self.assertFalse(shared_browser_pump.wait_event(event, 0.05))
        event.set()
        self.assertTrue(shared_browser_pump.wait_event(event, 5))

    def test_pump_is_per_thread(self):
        seen = []
        shared_browser_pump.register(lambda ms: seen.append("main"))
        try:
            other = threading.Thread(target=lambda: shared_browser_pump.sleep(0.02))
            other.start()
            other.join()
        finally:
            shared_browser_pump.unregister()

        self.assertEqual(seen, [])


if __name__ == "__main__":
    unittest.main()
