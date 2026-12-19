"""Async browser access for the publishing path (Local Chromium and GemLogin).

The sync version needed a keeper thread, a "pump" and a driver watchdog for one reason: Playwright's sync API only
services a connection while the thread that owns it is inside a Playwright call. On one event loop none of that is
needed. A single Playwright driver serves every task, so:

* a profile's browser is opened once and shared by every platform upload that asks for it (reference counted),
* the last task to leave closes it,
* a dead driver makes the pending ``await`` raise, instead of spinning, so there is no watchdog.

Use it through a hub, one per publishing run::

    async with AsyncBrowserHub() as hub:
        async with hub.connect(profile, gemlogin_profile_id, api_url) as session:
            page = await session.new_page()

``current_hub()`` / ``hub_scope()`` let an uploader find the hub of the pipeline that started it, or open a private
one when it is called on its own.
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from playwright.async_api import async_playwright

from core.errors import ConfigurationError
from services.browser.browser_profile_service import browser_provider
from services.browser.gemlogin_browser_service import (
    _ensure_playwright_shared_worker_compatibility,
    _is_cdp_reachable,
    _record_profile_health,
    _wait_for_cdp,
    cdp_endpoint,
    clear_gemlogin_debug_address,
    get_gemlogin_debug_address,
    is_gemlogin_connection_error,
    restart_gemlogin_profile,
)
from services.browser.local_chromium_browser_service import (
    _record_health,
    close_manual_profile_browser,
    local_chromium_launch_options,
    _running_browser_cdp_endpoint,
)
from services.browser.local_chromium_config import (
    LocalChromiumError,
    resolve_local_chromium_config,
    summarize_local_chromium_error,
)
from services.browser.local_chromium_recovery import (
    _browser_processes_using,
    ensure_local_profile_unlocked,
    inspect_local_chromium_profile,
    quarantine_stale_profile_locks,
    wait_for_local_profile_unlocked,
)

LOGGER = logging.getLogger(__name__)


async def _answer_dialog(dialog) -> None:
    """Playwright's driver closes a dialog by itself unless a listener exists; losing a race is not an error."""
    try:
        if dialog.type == "beforeunload":
            await dialog.accept()
        else:
            await dialog.dismiss()
    except Exception:
        pass  # another client answered first


def answer_dialogs(*contexts) -> None:
    for context in contexts:
        listen = getattr(context, "on", None)
        if callable(listen):
            listen("dialog", _answer_dialog)


@dataclass(eq=False)
class BrowserSession:
    """What an uploader gets: the shared browser context and a way to open a tab for itself."""

    provider: str
    context: Any
    browser: Any = None  # a connected Browser (GemLogin / attached local); None for a launched persistent context
    key: str = ""
    _extra_pages: list = field(default_factory=list)

    async def new_page(self, *, timeout_ms: int = 15_000):
        """Open a tab for this task. GemLogin tabs are created in the background so no window steals focus."""
        if self.provider == "gemlogin" and self.browser is not None:
            return await _create_background_page(self.browser, self.context, timeout_ms=timeout_ms)
        try:
            return await self.context.new_page()
        except Exception as exc:
            raise LocalChromiumError("Không thể tạo tab automation trong local Chromium.") from exc


async def _create_background_page(browser, context, *, timeout_ms: int = 15_000):
    session = await browser.new_browser_cdp_session()
    try:
        async with context.expect_page(timeout=timeout_ms) as page_info:
            await session.send("Target.createTarget", {"url": "about:blank", "background": True})
        page = await page_info.value
        await page.wait_for_load_state("commit", timeout=timeout_ms)
        return page
    except Exception as exc:
        raise RuntimeError(
            "Không thể tạo tab automation ở chế độ nền; đã dừng để tránh giành focus."
        ) from exc
    finally:
        try:
            await session.detach()
        except Exception:
            pass


@dataclass(eq=False)
class _Entry:
    """One open browser, shared by every task that asked for the same profile."""

    key: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    refs: int = 0
    session: BrowserSession | None = None
    close: Any = None  # async callable that really closes / disconnects it

    def alive(self) -> bool:
        session = self.session
        if session is None:
            return False
        browser = session.browser
        if browser is not None:
            try:
                return bool(browser.is_connected())
            except Exception:
                return False
        return not getattr(session.context, "_relay_closed", False)


class AsyncBrowserHub:
    """Owns the single Playwright driver of a publishing run and the browsers opened through it."""

    def __init__(self) -> None:
        self._playwright = None
        self._playwright_lock = asyncio.Lock()
        self._entries: dict[str, _Entry] = {}
        self._entries_lock = asyncio.Lock()
        self._token = None

    async def __aenter__(self) -> "AsyncBrowserHub":
        self._token = _hub.set(self)
        return self

    async def __aexit__(self, *exc_info) -> None:
        try:
            await self.aclose()
        finally:
            if self._token is not None:
                try:
                    _hub.reset(self._token)
                except ValueError:
                    _hub.set(None)  # exited from a different context than it was entered in
                self._token = None

    async def aclose(self) -> None:
        entries = list(self._entries.values())
        self._entries.clear()
        for entry in entries:
            await self._close_entry(entry)
        playwright, self._playwright = self._playwright, None
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception:
                LOGGER.debug("Không dừng được Playwright driver sạch sẽ.", exc_info=True)

    async def _driver(self):
        async with self._playwright_lock:
            if self._playwright is None:
                self._playwright = await async_playwright().start()
            return self._playwright

    async def _close_entry(self, entry: _Entry) -> None:
        close, entry.close = entry.close, None
        if close is not None:
            try:
                await close()
            except Exception:
                LOGGER.debug("Không đóng được trình duyệt %s sạch sẽ.", entry.key, exc_info=True)

    async def _entry(self, key: str) -> _Entry:
        async with self._entries_lock:
            entry = self._entries.get(key)
            if entry is None:
                entry = _Entry(key=key)
                self._entries[key] = entry
            return entry

    @asynccontextmanager
    async def connect(
        self,
        browser_profile_id: str,
        api_url: str,
        *,
        profile_config: dict[str, Any] | None = None,
        attempts: int = 3,
        retry_delay_seconds: float = 2,
        cdp_ready_timeout_seconds: float = 20,
        resource_saving: bool = False,
    ) -> AsyncIterator[BrowserSession]:
        provider = browser_provider(profile_config)
        if provider == "local_chromium":
            config = resolve_local_chromium_config(profile_config or {})
            key = f"local:{config.key}:{int(bool(resource_saving))}"
        else:
            profile_id = str(browser_profile_id or "").strip()
            if not profile_id:
                raise RuntimeError("Chưa cấu hình GemLogin Profile ID.")
            key = f"gemlogin:{profile_id}"
        entry = await self._entry(key)
        async with entry.lock:
            if not entry.alive():
                if entry.close is not None:
                    await self._close_entry(entry)
                entry.session = None
                if provider == "local_chromium":
                    await self._open_local(
                        entry, profile_config or {}, attempts, retry_delay_seconds, resource_saving
                    )
                else:
                    await self._open_gemlogin(
                        entry,
                        profile_id,
                        api_url,
                        attempts,
                        retry_delay_seconds,
                        cdp_ready_timeout_seconds,
                    )
            entry.refs += 1
            session = entry.session
        try:
            yield session
        except Exception as exc:
            if provider == "gemlogin" and is_gemlogin_connection_error(exc):
                clear_gemlogin_debug_address(profile_id)
                _record_profile_health(profile_id, "disconnected", error=exc)
            raise
        finally:
            async with entry.lock:
                entry.refs = max(0, entry.refs - 1)
                if entry.refs == 0:
                    # The entry stays registered (closed): a task already waiting on its lock must reuse it,
                    # not open a second browser for the same profile.
                    await self._close_entry(entry)
                    entry.session = None

    # ── Local Chromium ────────────────────────────────────────────────────────────────────────────
    async def _open_local(self, entry, profile_config, attempts, retry_delay_seconds, resource_saving) -> None:
        config = resolve_local_chromium_config(profile_config)
        inspection = await asyncio.to_thread(
            inspect_local_chromium_profile, profile_config, repair_stale_locks=True
        )
        if not inspection.get("ready"):
            if inspection.get("code") == "profile_in_use":
                attached = await self._attach_local(entry, config)
                if attached:
                    return
                # Not one of ours: a sign-in window somebody left open. Close it politely and carry on.
                if await asyncio.to_thread(close_manual_profile_browser, profile_config):
                    inspection = await asyncio.to_thread(
                        inspect_local_chromium_profile, profile_config, repair_stale_locks=True
                    )
            if not inspection.get("ready"):
                raise LocalChromiumError(
                    f"{inspection.get('message')} {inspection.get('suggested_action')}".strip()
                )

        def prepare() -> None:
            if not wait_for_local_profile_unlocked(config):
                if _browser_processes_using(config.user_data_dir):
                    ensure_local_profile_unlocked(config)
                else:
                    LOGGER.info("Dọn file khóa tồn đọng trước khi mở Chromium: %s", config.key)
                    quarantine_stale_profile_locks(config)

        await asyncio.to_thread(prepare)
        max_attempts = max(1, int(attempts))
        delay = max(0.0, float(retry_delay_seconds))
        driver = await self._driver()
        last_error: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            safe_mode = attempt > 1
            context = None
            try:
                if safe_mode:
                    recheck = await asyncio.to_thread(
                        inspect_local_chromium_profile, profile_config, repair_stale_locks=True
                    )
                    if not recheck.get("ready"):
                        raise LocalChromiumError(str(recheck.get("message") or ""))
                _record_health(
                    config.key,
                    "recovering" if safe_mode else "starting",
                    safe_mode=safe_mode,
                    attempt=attempt,
                    max_attempts=max_attempts,
                )
                context = await driver.chromium.launch_persistent_context(
                    **local_chromium_launch_options(
                        config, safe_mode=safe_mode, resource_saving=resource_saving
                    )
                )
                answer_dialogs(context)
                context.on("close", lambda *_args, ctx=context: setattr(ctx, "_relay_closed", True))
                _record_health(
                    config.key,
                    "recovered" if safe_mode else "healthy",
                    safe_mode=safe_mode,
                    attempt=attempt,
                    max_attempts=max_attempts,
                )
                session = BrowserSession(provider="local_chromium", context=context, key=config.key)

                async def close(context=context) -> None:
                    setattr(context, "_relay_closed", True)
                    try:
                        await context.close()
                    except Exception:
                        pass
                    await asyncio.to_thread(wait_for_local_profile_unlocked, config, timeout_seconds=10)

                entry.session, entry.close = session, close
                return
            except Exception as exc:
                last_error = exc
                _record_health(
                    config.key,
                    "unhealthy",
                    summarize_local_chromium_error(exc),
                    safe_mode=safe_mode,
                    attempt=attempt,
                    max_attempts=max_attempts,
                )
                if context is not None:
                    try:
                        await context.close()
                    except Exception:
                        pass
                if attempt < max_attempts and delay:
                    await asyncio.sleep(delay)
        raise LocalChromiumError(
            f"Không thể mở Chromium profile sau {max_attempts} lần: "
            f"{summarize_local_chromium_error(last_error)}"
        ) from last_error

    async def _attach_local(self, entry, config) -> bool:
        """The profile is already open (another Relay process): attach over its local CDP endpoint."""
        endpoint = _running_browser_cdp_endpoint(config)
        deadline = time.monotonic() + 2
        while not endpoint and time.monotonic() < deadline:
            await asyncio.sleep(0.2)
            endpoint = _running_browser_cdp_endpoint(config)
        if not endpoint:
            return False
        driver = await self._driver()
        try:
            browser = await driver.chromium.connect_over_cdp(endpoint, timeout=config.launch_timeout_ms)
            if not browser.contexts:
                await browser.close()
                raise LocalChromiumError("Chromium đang chạy nhưng CDP không có context.")
        except Exception as exc:
            LOGGER.warning("Không thể dùng chung Chromium đang chạy qua CDP: %s", exc)
            return False
        answer_dialogs(*browser.contexts)
        _record_health(config.key, "healthy", attached=True)
        entry.session = BrowserSession(
            provider="local_chromium", context=browser.contexts[0], browser=browser, key=config.key
        )

        async def close(browser=browser) -> None:
            try:
                await browser.close()  # a CDP-attached browser is only disconnected
            except Exception:
                pass

        entry.close = close
        return True

    # ── GemLogin ──────────────────────────────────────────────────────────────────────────────────
    async def _open_gemlogin(
        self, entry, profile_id, api_url, attempts, retry_delay_seconds, cdp_ready_timeout_seconds
    ) -> None:
        max_attempts = max(1, int(attempts))
        delay = max(0.0, float(retry_delay_seconds))
        _record_profile_health(profile_id, "checking")
        await asyncio.to_thread(_ensure_playwright_shared_worker_compatibility)
        current_address = ""
        last_error: Exception | None = None
        restart_required = False
        for attempt in range(1, max_attempts + 1):
            try:
                if restart_required:
                    current_address = await asyncio.to_thread(
                        restart_gemlogin_profile, profile_id, api_url, restart_delay_seconds=delay
                    )
                    restart_required = False
                elif not current_address:
                    current_address = await asyncio.to_thread(get_gemlogin_debug_address, profile_id, api_url)
                ready = await asyncio.to_thread(
                    _wait_for_cdp, current_address, timeout_seconds=cdp_ready_timeout_seconds
                )
                if not ready:
                    raise ConnectionError(f"CDP {current_address} của Profile {profile_id} không phản hồi.")
                driver = await self._driver()
                browser = await driver.chromium.connect_over_cdp(cdp_endpoint(current_address))
                if not browser.contexts:
                    await browser.close()
                    raise RuntimeError("Không tìm thấy phiên trình duyệt sau khi kết nối CDP.")
                answer_dialogs(*browser.contexts)
            except Exception as exc:
                last_error = exc
                alive = bool(current_address) and await asyncio.to_thread(_is_cdp_reachable, current_address)
                if current_address and not alive:
                    clear_gemlogin_debug_address(profile_id)
                    restart_required = True
                if attempt >= max_attempts:
                    break
                _record_profile_health(
                    profile_id,
                    "recovering" if restart_required else "retrying",
                    debug_address=current_address,
                    error=exc,
                )
                if not restart_required and delay:
                    await asyncio.sleep(delay)
                continue
            _record_profile_health(profile_id, "healthy", debug_address=current_address)

            async def close(browser=browser) -> None:
                try:
                    await browser.close()
                except Exception:
                    pass

            entry.session = BrowserSession(
                provider="gemlogin", context=browser.contexts[0], browser=browser, key=profile_id
            )
            entry.close = close
            return
        _record_profile_health(profile_id, "unhealthy", debug_address=current_address, error=last_error)
        raise RuntimeError(
            f"Không thể phục hồi kết nối GemLogin Profile {profile_id} sau {max_attempts} lần; "
            f"endpoint cuối: {current_address or 'không xác định'}. Chi tiết: {last_error}"
        ) from last_error


_hub: ContextVar[AsyncBrowserHub | None] = ContextVar("relay_browser_hub", default=None)


def current_hub() -> AsyncBrowserHub | None:
    return _hub.get()


@asynccontextmanager
async def hub_scope() -> AsyncIterator[AsyncBrowserHub]:
    """The hub of the running pipeline, or a private one that closes when the scope ends."""
    hub = _hub.get()
    if hub is not None:
        yield hub
        return
    async with AsyncBrowserHub() as private:
        yield private


@asynccontextmanager
async def connected_browser_profile(
    browser_profile_id: str,
    api_url: str,
    *,
    profile_config: dict[str, Any] | None = None,
    **options: Any,
) -> AsyncIterator[BrowserSession]:
    """Async twin of ``browser_profile_service.connected_browser_profile``."""
    if browser_provider(profile_config) not in {"local_chromium", "gemlogin"}:
        raise ConfigurationError("Nhà cung cấp trình duyệt không được hỗ trợ.")
    async with hub_scope() as hub:
        async with hub.connect(browser_profile_id, api_url, profile_config=profile_config, **options) as session:
            yield session
