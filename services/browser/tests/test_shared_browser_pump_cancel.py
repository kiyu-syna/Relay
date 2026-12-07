import threading
import time
import unittest

from services.browser import shared_browser_pump
from services.runtime.workload_coordinator import WorkloadCancelled


class CancelCheckTests(unittest.TestCase):
    def tearDown(self):
        shared_browser_pump.set_cancel_check(None)

    def test_sleep_raises_once_the_job_is_cancelled(self):
        cancelled = threading.Event()
        shared_browser_pump.set_cancel_check(cancelled.is_set)
        shared_browser_pump.sleep(0.01)  # not cancelled: just sleeps
        cancelled.set()
        time.sleep(1.1)  # the check runs at most once a second
        with self.assertRaises(WorkloadCancelled):
            shared_browser_pump.sleep(0.01)

    def test_without_a_check_nothing_changes(self):
        shared_browser_pump.set_cancel_check(None)
        shared_browser_pump.sleep(0.01)


if __name__ == "__main__":
    unittest.main()
