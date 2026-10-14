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

_local = threading.local()
_STEP_SECONDS = 0.3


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
