"""Run an async uploader against a real headless Chrome whose network is a fake site.

``Harness`` launches Chrome, routes the platform's real hostnames to HTML the test supplies, and swaps the
uploader's browser connection for that Chrome. Nothing leaves the machine and no account is touched, yet the
uploader's own code (selectors, waits, request/response listeners, file attach) really runs in a browser.
"""
from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from core.patchright_runtime import async_playwright

from services.browser.async_browser import BrowserSession

CHROME_CANDIDATES = (
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
)


def browser_executable() -> str | None:
    for candidate in CHROME_CANDIDATES:
        if candidate.is_file():
            return str(candidate)
    return None


class Harness:
    def __init__(self, uploader_module: str):
        self.uploader_module = uploader_module
        self.requests: list[tuple[str, str]] = []
        self._stack = contextlib.AsyncExitStack()
        self.context = None

    async def __aenter__(self) -> "Harness":
        playwright = await async_playwright().start()
        self._stack.push_async_callback(playwright.stop)
        browser = await playwright.chromium.launch(executable_path=browser_executable(), headless=True)
        self._stack.push_async_callback(browser.close)
        self.context = await browser.new_context()
        harness = self

        @contextlib.asynccontextmanager
        async def fake_connect(*_args, **_kwargs):
            yield BrowserSession(provider="local_chromium", context=harness.context, key="test")

        patcher = patch(f"{self.uploader_module}.connected_browser_profile", fake_connect)
        patcher.start()
        self._stack.callback(patcher.stop)
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self._stack.aclose()

    async def route(self, pattern: str, handler) -> None:
        """``handler(route, request)`` is awaited for every request matching ``pattern``."""

        async def wrapped(route, request):
            self.requests.append((request.method, request.url))
            await handler(route, request)

        await self.context.route(pattern, wrapped)


def fake_video(directory: str, name: str = "clip.mp4", size: int = 4096) -> str:
    path = Path(directory) / name
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\0" * size)
    return str(path)


def temp_dir():
    return tempfile.TemporaryDirectory()
