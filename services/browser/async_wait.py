"""Async replacements for ``shared_browser_pump`` waits.

With Playwright's sync API a thread had to keep "pumping" its connection while it waited. On an event loop
that is not needed: ``await asyncio.sleep`` already lets every Playwright connection run. What stays is the
cancel check: an upload waits all the time (for 100%, for the post to be confirmed), and a cancelled job must
stop in the middle of that wait instead of finishing the post.

The check lives in a ``ContextVar`` so each asyncio task (one per platform upload) has its own.
"""
from __future__ import annotations

import asyncio
import inspect
import time
from contextvars import ContextVar
from typing import Awaitable, Callable

_cancel_check: ContextVar[Callable[[], bool] | None] = ContextVar("relay_cancel_check", default=None)
_cancel_checked_at: ContextVar[float] = ContextVar("relay_cancel_checked_at", default=0.0)
_CANCEL_CHECK_EVERY = 1.0


def set_cancel_check(check: Callable[[], bool] | None) -> None:
    """Make every ``sleep`` / ``wait_until`` in this task raise ``WorkloadCancelled`` once ``check()`` is true."""
    _cancel_check.set(check)
    _cancel_checked_at.set(0.0)


def raise_if_cancelled() -> None:
    check = _cancel_check.get()
    if check is None:
        return
    now = time.monotonic()
    if now - _cancel_checked_at.get() < _CANCEL_CHECK_EVERY:
        return
    _cancel_checked_at.set(now)
    try:
        cancelled = bool(check())
    except Exception:
        return
    if cancelled:
        from services.runtime.workload_coordinator import WorkloadCancelled

        raise WorkloadCancelled("Đã hủy khi đang đăng.")


async def _tick_live_view() -> None:
    from services.browser import live_view

    await live_view.atick()


async def sleep(seconds: float) -> None:
    """``asyncio.sleep`` that also honours the cancel check and keeps the live picture fresh."""
    raise_if_cancelled()
    deadline = time.monotonic() + max(0.0, float(seconds))
    while True:
        await _tick_live_view()  # inside the loop: a long wait must not freeze a picture someone is watching
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        await asyncio.sleep(min(0.3, remaining))
        raise_if_cancelled()


async def wait_until(
    ready: Callable[[], object | Awaitable[object]],
    max_seconds: float,
    *,
    step: float = 0.25,
) -> bool:
    """Wait for ``ready()`` (sync or async) to turn truthy, for at most ``max_seconds``.

    An error counts as "not ready yet". Never longer than the fixed sleep it replaces.
    """
    deadline = time.monotonic() + max_seconds
    while True:
        try:
            value = ready()
            if inspect.isawaitable(value):
                value = await value
            if value:
                return True
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        if time.monotonic() >= deadline:
            return False
        await sleep(min(step, max(0.0, deadline - time.monotonic())))


async def wait_event(event: asyncio.Event, seconds: float) -> bool:
    """``event.wait()`` with a timeout; True when the event is set, like ``threading.Event.wait``."""
    try:
        await asyncio.wait_for(event.wait(), timeout=max(0.0, float(seconds)))
    except asyncio.TimeoutError:
        pass
    return event.is_set()
