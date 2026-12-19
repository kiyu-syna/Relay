import asyncio
import time
import unittest

from services.browser import async_wait
from services.runtime.workload_coordinator import WorkloadCancelled


class AsyncWaitTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        async_wait.set_cancel_check(None)

    async def test_sleep_waits_about_the_asked_time(self):
        started = time.monotonic()
        await async_wait.sleep(0.5)
        self.assertGreaterEqual(time.monotonic() - started, 0.45)

    async def test_wait_until_returns_as_soon_as_ready_and_accepts_async_checks(self):
        flag = {"n": 0}

        async def ready():
            flag["n"] += 1
            return flag["n"] >= 3

        started = time.monotonic()
        self.assertTrue(await async_wait.wait_until(ready, 10, step=0.05))
        self.assertLess(time.monotonic() - started, 2)

    async def test_wait_until_gives_up_after_the_deadline_and_treats_errors_as_not_ready(self):
        def broken():
            raise RuntimeError("page closed")

        started = time.monotonic()
        self.assertFalse(await async_wait.wait_until(broken, 0.4, step=0.05))
        self.assertLess(time.monotonic() - started, 2)

    async def test_a_cancelled_job_stops_the_wait_instead_of_finishing_it(self):
        async_wait.set_cancel_check(lambda: True)
        started = time.monotonic()
        with self.assertRaises(WorkloadCancelled):
            await async_wait.sleep(30)
        self.assertLess(time.monotonic() - started, 2)

    async def test_cancel_checks_are_per_task(self):
        async def cancelled_task():
            async_wait.set_cancel_check(lambda: True)
            with self.assertRaises(WorkloadCancelled):
                await async_wait.sleep(5)
            return "cancelled"

        async def free_task():
            await asyncio.sleep(0.1)
            await async_wait.sleep(0.3)  # never sees the other task's check
            return "finished"

        results = await asyncio.gather(cancelled_task(), free_task())
        self.assertEqual(results, ["cancelled", "finished"])

    async def test_a_failing_cancel_check_never_cancels(self):
        def broken():
            raise RuntimeError("boom")

        async_wait.set_cancel_check(broken)
        await async_wait.sleep(0.2)

    async def test_wait_event(self):
        event = asyncio.Event()
        self.assertFalse(await async_wait.wait_event(event, 0.1))
        asyncio.get_running_loop().call_later(0.1, event.set)
        self.assertTrue(await async_wait.wait_event(event, 3))


if __name__ == "__main__":
    unittest.main()
