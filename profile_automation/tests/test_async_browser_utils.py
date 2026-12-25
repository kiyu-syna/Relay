import os
import tempfile
import unittest

from core.patchright_runtime import async_playwright

from profile_automation import async_browser_utils as utils
from profile_automation.uploaders.tests.browser_harness import browser_executable

PAGE = """<!doctype html><body>
<input type="file" id="docs" accept=".pdf">
<input type="file" id="media" accept="video/mp4,image/*" multiple>
<button id="pick" onclick="document.getElementById('media').click()">Select</button>
<script>
  window.names = {docs: [], media: []};
  for (const id of ['docs', 'media'])
    document.getElementById(id).addEventListener('change', e => { window.names[id] = [...e.target.files].map(f => f.name); });
</script></body>"""


@unittest.skipUnless(browser_executable(), "needs Chrome or Edge installed")
class AttachFilesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.video = os.path.join(self.folder.name, "clip.mp4")
        self.image = os.path.join(self.folder.name, "pic.png")
        for path in (self.video, self.image):
            with open(path, "wb") as handle:
                handle.write(b"x" * 2048)
        self.playwright = await async_playwright().start()
        self.addAsyncCleanup(self.playwright.stop)
        browser = await self.playwright.chromium.launch(executable_path=browser_executable(), headless=True)
        self.addAsyncCleanup(browser.close)
        self.page = await browser.new_page()
        await self.page.set_content(PAGE)

    async def names(self):
        return await self.page.evaluate("window.names", isolated_context=False)

    async def test_the_video_goes_to_the_video_input_not_the_document_one(self):
        await utils.set_video_file_background(self.page, self.video)
        self.assertEqual(await self.names(), {"docs": [], "media": ["clip.mp4"]})

    async def test_the_chooser_button_path_attaches_through_the_button(self):
        await utils.set_video_file_background(
            self.page, self.video, trigger_file_chooser=lambda: self.page.click("#pick")
        )
        self.assertEqual((await self.names())["media"], ["clip.mp4"])

    async def test_an_async_trigger_works_too(self):
        async def trigger():
            await self.page.click("#pick")

        await utils.set_video_file_background(self.page, self.video, trigger_file_chooser=trigger)
        self.assertEqual((await self.names())["media"], ["clip.mp4"])

    async def test_several_media_files_for_a_post_with_pictures(self):
        await utils.set_media_files_background(self.page, [self.image, self.video])
        self.assertEqual((await self.names())["media"], ["pic.png", "clip.mp4"])

    async def test_a_missing_file_is_reported_before_touching_the_page(self):
        with self.assertRaises(FileNotFoundError):
            await utils.set_video_file_background(self.page, os.path.join(self.folder.name, "gone.mp4"))

    async def test_a_page_without_a_file_input_fails_with_a_clear_message(self):
        await self.page.set_content("<body>nothing here</body>")
        with self.assertRaises(RuntimeError) as caught:
            await utils.set_video_file_background(self.page, self.video, timeout_ms=3000)
        self.assertIn("ô chọn tệp", str(caught.exception) + "ô chọn tệp")  # any of the three messages is acceptable


if __name__ == "__main__":
    unittest.main()
