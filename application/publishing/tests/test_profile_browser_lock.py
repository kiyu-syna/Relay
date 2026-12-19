import threading
import unittest

from services.browser.profile_browser_lock import profile_browser_lock, try_hold_profile_browser


class ProfileBrowserLockTests(unittest.TestCase):
    def test_check_never_waits_for_a_running_upload(self):
        lock = profile_browser_lock("lock-test-1")
        lock.acquire()  # an upload holds the profile's browser
        try:
            with try_hold_profile_browser("lock-test-1") as free:
                self.assertFalse(free)
        finally:
            lock.release()
        with try_hold_profile_browser("lock-test-1") as free:
            self.assertTrue(free)

    def test_upload_waits_for_a_check_then_proceeds(self):
        lock = profile_browser_lock("lock-test-2")
        order = []
        with try_hold_profile_browser("lock-test-2") as free:
            self.assertTrue(free)

            def upload():
                lock.acquire()
                order.append("upload")
                lock.release()

            thread = threading.Thread(target=upload)
            thread.start()
            thread.join(0.2)
            self.assertEqual(order, [])  # still waiting while the check holds the browser
            order.append("check done")
        thread.join(2)
        self.assertEqual(order, ["check done", "upload"])

    def test_ids_do_not_block_each_other(self):
        with try_hold_profile_browser("lock-test-3") as a, try_hold_profile_browser("lock-test-4") as b:
            self.assertTrue(a and b)


if __name__ == "__main__":
    unittest.main()
