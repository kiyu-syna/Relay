"""Wait helper for the thread that owns a Chromium launched through Playwright.

Playwright's sync API only services a browser connection while the thread that launched it is
inside a Playwright call. Other threads attached to the same Chromium over CDP therefore hang when
the owner waits with a plain ``time.sleep``. The owner thread registers a ``pump`` here and waits
through ``sleep`` so it stays serviced.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from services.browser import live_view

_local = threading.local()
_STEP_SECONDS = 0.3
_CANCEL_CHECK_EVERY = 1.0


def set_cancel_check(check: Callable[[], bool] | None) -> None:
    """Make every ``sleep`` / ``wait_event`` in this thread raise ``WorkloadCancelled`` once ``check()`` is true.

    The uploaders wait through these helpers all the time (for the upload to reach 100%, for the post to be
    confirmed), so this is what lets a cancelled job stop in the middle of an upload instead of finishing it.
    """
    _local.cancel_check = check
    _local.cancel_checked_at = 0.0


def raise_if_cancelled() -> None:
    check = getattr(_local, "cancel_check", None)
    if check is None:
        return
    now = time.monotonic()
    if now - getattr(_local, "cancel_checked_at", 0.0) < _CANCEL_CHECK_EVERY:
        return
    _local.cancel_checked_at = now
    try:
        cancelled = bool(check())
    except Exception:
        return
    if cancelled:
        from services.runtime.workload_coordinator import WorkloadCancelled

        raise WorkloadCancelled("Đã hủy khi đang đăng.")


def register(pump: Callable[[int], None]) -> None:
    """Use ``pump(milliseconds)`` (a Playwright wait) for ``sleep`` calls in this thread."""
    _local.pump = pump


def unregister() -> None:
    _local.pump = None


def wait_event(event: threading.Event, seconds: float) -> bool:
    """``event.wait(seconds)`` that keeps this thread's Playwright connection serviced.

    Returns True when the event is set, like ``Event.wait``.
    """
    if getattr(_local, "pump", None) is None:
        return event.wait(seconds)
    deadline = time.monotonic() + max(0.0, float(seconds))
    while not event.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        sleep(min(_STEP_SECONDS, remaining))
    return event.is_set()


def sleep(seconds: float) -> None:
    """``time.sleep`` that keeps this thread's Playwright connection serviced when it owns one."""
    raise_if_cancelled()
    live_view.tick()
    pump = getattr(_local, "pump", None)
    if pump is None:
        time.sleep(seconds)
        return
    deadline = time.monotonic() + max(0.0, float(seconds))
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        step = min(_STEP_SECONDS, remaining)
        try:
            pump(max(1, int(step * 1000)))
        except Exception:
            # No usable page to wait on (closed or not created yet): plain sleep instead.
            time.sleep(step)


def wait_until(ready: Callable[[], object], max_seconds: float, *, step: float = 0.25, sleep_with=None) -> bool:
    """Wait for ``ready()`` to turn truthy, for at most ``max_seconds``. An error counts as not ready yet.

    Replaces fixed sleeps in the uploaders: never longer than the sleep it replaces, shorter when the page
    is ready sooner. ``sleep_with`` lets a caller pass its own (patchable) sleep.
    """
    pause = sleep_with or sleep
    waited = 0.0
    deadline = time.monotonic() + max_seconds  # a slow ready() must not stretch the wait
    while True:
        try:
            if ready():
                return True
        except Exception:
            pass
        if waited >= max_seconds or time.monotonic() >= deadline:
            return False
        pause(step)
        waited += step
