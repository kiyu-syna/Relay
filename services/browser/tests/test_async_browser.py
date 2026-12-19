import asyncio
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch

from profile_automation.uploaders.tests.browser_harness import browser_executable
from services.browser import async_browser
from services.browser.async_browser import AsyncBrowserHub, BrowserSession


class FakeContext:
    pass


class HubSharingTests(unittest.IsolatedAsyncioTestCase):
    """The hub opens one browser per profile and shares it; its own bookkeeping, without a real browser."""

    def setUp(self):
        self.opened = 0
        self.closed = 0
        hub = self

        async def fake_open_local(self_hub, entry, profile_config, attempts, retry_delay_seconds, resource_saving):
            hub.opened += 1
            await asyncio.sleep(0.05)  # a slow launch: concurrent tasks must wait for it, not start another
            context = FakeContext()

            async def close():
                hub.closed += 1
                context._relay_closed = True

            entry.session = BrowserSession(provider="local_chromium", context=context, key=entry.key)
            entry.close = close

        class Config:
            key = "profile-a"

        patches = [
            patch.object(AsyncBrowserHub, "_open_local", fake_open_local),
            patch.object(async_browser, "resolve_local_chromium_config", lambda profile: Config()),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.profile = {"browser": {"provider": "local_chromium"}}

    async def _use(self, hub, hold=0.1):
        async with hub.connect("1", "", profile_config=self.profile) as session:
            await asyncio.sleep(hold)
            return id(session.context)

    async def test_concurrent_tasks_share_one_browser(self):
        async with AsyncBrowserHub() as hub:
            ids = await asyncio.gather(*[self._use(hub) for _ in range(5)])
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(self.opened, 1)
        self.assertEqual(self.closed, 1)

    async def test_the_browser_closes_with_its_last_user_and_reopens_for_the_next(self):
        async with AsyncBrowserHub() as hub:
            await self._use(hub)
            self.assertEqual(self.closed, 1)
            await self._use(hub)
            self.assertEqual(self.opened, 2)

    async def test_a_browser_that_died_is_replaced(self):
        async with AsyncBrowserHub() as hub:
            async with hub.connect("1", "", profile_config=self.profile) as first:
                first.context._relay_closed = True  # the user closed the window
                async with hub.connect("1", "", profile_config=self.profile) as second:
                    self.assertIsNot(first.context, second.context)
        self.assertEqual(self.opened, 2)

    async def test_leaving_the_hub_closes_everything(self):
        async with AsyncBrowserHub() as hub:
            context_manager = hub.connect("1", "", profile_config=self.profile)
            await context_manager.__aenter__()
        self.assertEqual(self.closed, 1)

    async def test_a_failing_task_still_releases_its_hold(self):
        async with AsyncBrowserHub() as hub:
            with self.assertRaises(ValueError):
                async with hub.connect("1", "", profile_config=self.profile):
                    raise ValueError("platform error")
            self.assertEqual(self.closed, 1)

    async def test_the_scope_helper_reuses_the_running_hub(self):
        async with AsyncBrowserHub() as hub:
            async with async_browser.hub_scope() as inner:
                self.assertIs(inner, hub)
        self.assertIsNone(async_browser.current_hub())


@unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
class HubWithRealChromeTests(unittest.IsolatedAsyncioTestCase):
    async def test_three_tasks_share_one_real_chrome_and_each_gets_its_own_tab(self):
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(os.path.join(folder, "Default"))
            for name in ("Local State", os.path.join("Default", "Preferences")):
                with open(os.path.join(folder, name), "w") as handle:
                    handle.write("{}")
            profile = {
                "browser": {
                    "provider": "local_chromium",
                    "user_data_dir": folder,
                    "executable_path": browser_executable(),
                    "headless": True,
                }
            }

            async def worker(hub, name):
                async with hub.connect("1", "", profile_config=profile) as session:
                    page = await session.new_page()
                    await page.goto(f"data:text/html,<title>{name}</title>")
                    title = await page.title()
                    await asyncio.sleep(0.3)
                    await page.close()
                    return title, id(session.context)

            async with AsyncBrowserHub() as hub:
                results = await asyncio.gather(*[worker(hub, f"w{i}") for i in range(3)])
        self.assertEqual(sorted(title for title, _ in results), ["w0", "w1", "w2"])
        self.assertEqual(len({context for _, context in results}), 1)


if __name__ == "__main__":
    unittest.main()
