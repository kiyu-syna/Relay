import asyncio
from pathlib import Path

from profile_automation.uploaders.cover_image import IMAGE_INPUT, apply_cover_image, cover_path_of


class _Field:
    def __init__(self, page):
        self.page = page
        self.last = self

    async def set_input_files(self, path, timeout=0):
        if self.page.fail:
            raise RuntimeError("no input")
        self.page.sent.append(path)


class _Page:
    def __init__(self, fail=False):
        self.fail = fail
        self.sent = []

    def locator(self, _selector):
        return _Field(self)


def _run(coro):
    return asyncio.run(coro)


def test_cover_path_of_ignores_missing_and_empty(tmp_path):
    image = tmp_path / "c.png"
    image.write_bytes(b"x")
    assert cover_path_of({"_runtime_cover_path": str(image)}) == str(image)
    assert cover_path_of({"_runtime_cover_path": str(tmp_path / "gone.png")}) == ""
    assert cover_path_of({}) == ""


def test_cover_is_handed_to_the_page(tmp_path):
    image = tmp_path / "c.png"
    image.write_bytes(b"x")
    page, notes = _Page(), []
    ok = _run(apply_cover_image(page, str(image), platform="YouTube", progress=lambda *a, **k: notes.append(a), step=5))
    assert ok and page.sent == [str(image)]


def test_failure_never_raises_and_reports_false(tmp_path):
    image = tmp_path / "c.png"
    image.write_bytes(b"x")
    page, notes = _Page(fail=True), []
    ok = _run(apply_cover_image(page, str(image), platform="YouTube", progress=lambda *a, **k: notes.append(k), step=5))
    assert ok is False and notes and notes[-1].get("level") == "warning"


def test_no_cover_does_nothing():
    page = _Page()
    assert _run(apply_cover_image(page, "", platform="TikTok", progress=lambda *a, **k: None, step=6)) is False
    assert page.sent == []


def test_default_inputs_never_include_one_that_takes_video():
    # Facebook's composer input takes images and video: a cover handed to it was posted with the reel.
    assert all(':not([accept*="video"])' in part for part in IMAGE_INPUT.split(", "))


def test_webp_cover_is_sent_as_jpeg(tmp_path):
    from PIL import Image

    image = tmp_path / "c.webp"
    Image.new("RGB", (8, 8), "red").save(image)
    page = _Page()
    assert _run(apply_cover_image(page, str(image), platform="YouTube", progress=lambda *a, **k: None, step=5))
    assert page.sent[0]["name"] == "c.jpg" and page.sent[0]["buffer"].startswith(b"\xff\xd8\xff")
