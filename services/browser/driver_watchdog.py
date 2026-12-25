"""Notices a Patchright driver that died under a publishing task, and frees the task.

Every task that attaches to the shared Chromium runs its own Patchright driver (a node process). When
that process exits, Patchright's sync client does not raise: it keeps switching to a dead dispatcher
and the task spins forever (one CPU core) while its job stays "uploading". The watchdog polls the
drivers of the registered tasks and, when one has exited, raises ``DriverExited`` inside that task's
thread so it fails like any other upload error and can be retried.

It also sends the drivers' stderr to a file, because that is where the reason for the exit is printed.
"""
from __future__ import annotations

import ctypes
import logging
import os
import threading
from pathlib import Path
from typing import Callable

LOGGER = logging.getLogger(__name__)
POLL_SECONDS = 2.0
LOG_NAME = "playwright-driver.log"


class DriverExited(BaseException):
    """The Patchright driver of this task is gone. Not an ``Exception`` so a broad ``except Exception``
    inside an uploader cannot swallow it and carry on spinning."""

    def __init__(self, message: str = "Trình điều khiển trình duyệt đã dừng đột ngột."):
        super().__init__(message)
        self.message = message


def _raise_in_thread(thread_id: int) -> bool:
    return ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(thread_id), ctypes.py_object(DriverExited)) == 1


def _driver_process(playwright):
    """The driver's process object, or None when this Patchright build keeps it elsewhere."""
    try:
        return playwright._impl_obj._connection._transport._proc
    except AttributeError:
        return None


def _exit_code(entry: dict):
    """The exit code of a driver that has exited; None while it runs.

    Only what Patchright itself recorded is trusted: asking the operating system as well was tried and
    can mistake a healthy driver for a gone one, which would cut off a working upload.
    """
    return getattr(entry["process"], "returncode", None)


class DriverWatchdog:
    def __init__(self, *, poll_seconds: float = POLL_SECONDS, inject: Callable[[int], bool] = _raise_in_thread):
        self.poll_seconds = poll_seconds
        self._inject = inject
        self._lock = threading.Lock()
        self._entries: dict[int, dict] = {}
        self._next = 0
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()

    def register(self, playwright, label: str = "") -> int | None:
        """Watch the driver of ``playwright`` on behalf of the calling thread. The token goes to ``unregister``."""
        process = _driver_process(playwright)
        if process is None:
            return None
        with self._lock:
            self._next += 1
            token = self._next
            self._entries[token] = {
                "thread_id": threading.get_ident(),
                "thread": threading.current_thread(),
                "process": process,
                "label": label or threading.current_thread().name,
                "reported": False,
            }
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="playwright-driver-watchdog", daemon=True)
                self._thread.start()
        return token

    def unregister(self, token: int | None) -> None:
        if token is None:
            return
        with self._lock:
            self._entries.pop(token, None)

    def _run(self) -> None:
        while True:
            self.check()
            self._wake.wait(self.poll_seconds)

    def check(self) -> int:
        """One round. Returns how many tasks were interrupted."""
        with self._lock:
            entries = list(self._entries.items())
        interrupted = 0
        for token, entry in entries:
            code = _exit_code(entry)
            if code is None:
                continue
            if not entry["reported"]:
                entry["reported"] = True
                LOGGER.error(
                    "Trình điều khiển Patchright của %s đã thoát (mã %s); dừng tác vụ đó. Chi tiết lỗi nằm trong %s.",
                    entry["label"], code, LOG_NAME,
                )
                try:
                    import re

                    from services.integrations.diagnostic_artifact_service import record_browser_diagnostic

                    match = re.search(r"profile[-_ ]?(\d+)", str(entry["label"]))
                    record_browser_diagnostic(
                        profile_id=match.group(1) if match else "",
                        platform="driver",
                        error=f"Trình điều khiển Patchright của {entry['label']} đã thoát (mã {code}). Chi tiết: {LOG_NAME}.",
                    )
                except Exception:
                    LOGGER.exception("Không ghi được lịch sử lỗi của trình điều khiển")
            # Sent again every round: the task may be inside a cleanup that blocks on the dead driver too.
            with self._lock:
                # Diagnostics can take long enough for the thread to finish this job and start another.
                if self._entries.get(token) is entry and entry["thread"].is_alive() and self._inject(entry["thread_id"]):
                    interrupted += 1
        return interrupted


WATCHDOG = DriverWatchdog()
register = WATCHDOG.register
unregister = WATCHDOG.unregister


def install_driver_log(directory: Path) -> Path | None:
    """From now on a Patchright driver started by this process writes its stderr to a file in ``directory``."""
    try:
        from patchright._impl import _transport
    except ImportError:
        return None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / LOG_NAME
        handle = open(path, "ab", buffering=0)
    except OSError:
        return None
    original = _transport._get_stderr_fileno

    def stderr_to_file():
        try:
            return handle.fileno()
        except (OSError, ValueError):
            return original()

    # Kept so the file stays open for as long as the process lives.
    _transport._relay_driver_log = handle
    _transport._get_stderr_fileno = stderr_to_file
    return path
