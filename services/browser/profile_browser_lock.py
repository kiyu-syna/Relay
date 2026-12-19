"""One owner at a time for a profile's browser.

Uploads open the profile in the async hub, while sign-in checks, scans and downloads open it through the
threaded service. Two owners of the same ``user_data_dir`` fight: one fails to launch ("profile in use") or the
browser is closed under the other (X/Instagram "Target page, context or browser has been closed").
Whoever needs the profile takes this lock; an upload waits for a short check, a check never waits for an upload.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator

_GUARD = threading.Lock()
_LOCKS: dict[str, threading.Lock] = {}


def profile_browser_lock(profile_id: object) -> threading.Lock:
    key = str(profile_id or "").strip()
    with _GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


@contextmanager
def try_hold_profile_browser(profile_id: object) -> Iterator[bool]:
    """Take the profile's browser if nobody has it; yields whether we got it. Never waits."""
    lock = profile_browser_lock(profile_id)
    got = lock.acquire(blocking=False)
    try:
        yield got
    finally:
        if got:
            lock.release()
