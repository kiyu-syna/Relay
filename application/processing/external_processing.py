"""Hand a downloaded video to the outside processor and wait for the finished file.

The wait is built to be re-entered: everything it needs is in the job, so a Relay restart,
a retry after a failed upload, or a second pass over the same job picks up where it was.
"""
from __future__ import annotations

import os
import threading
import time
import uuid
from typing import Any, Callable

from application.processing import processor_registry
from core.runtime_paths import runtime_root
from core.utils import logger

POLL_SECONDS = 2.0
STALE_AFTER_SECONDS = 120
STALE_CHECK_SECONDS = 15.0
# A processor that never shows up is not waited for forever.
OFFLINE_GIVE_UP_SECONDS = 15 * 60

# The settings the processor used last, for a profile that names no preset of its own.
LAST_USED_PRESET = "__last_used__"


class ProcessingFailed(RuntimeError):
    pass


class ProcessingCancelled(RuntimeError):
    pass


def processing_settings(profile: dict) -> dict[str, Any]:
    """The profile's processing choice, always in one shape."""
    raw = profile.get("processing") if isinstance(profile, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    return {
        "enabled": bool(raw.get("enabled", False)),
        "preset_id": str(raw.get("preset_id") or "").strip()[:80] or LAST_USED_PRESET,
        "preset_name": str(raw.get("preset_name") or "").strip()[:80],
    }


def processing_output_dir(profile_id: str) -> str:
    return str(runtime_root() / "processing" / str(profile_id))


class ExternalProcessing:
    def __init__(
        self,
        job_store,
        *,
        registry=processor_registry,
        clock: Callable[[], float] = time.monotonic,
        poll_seconds: float = POLL_SECONDS,
    ):
        self.jobs = job_store
        self.registry = registry
        self.clock = clock
        self.poll_seconds = poll_seconds

    def run(
        self,
        profile_id: str,
        video_id: str,
        profile: dict,
        input_path: str,
        stop_event: threading.Event | None = None,
    ) -> str:
        """The path of the processed video. Raises ProcessingFailed, ProcessingCancelled or InterruptedError."""
        settings = processing_settings(profile)
        job = self.jobs.get_job(profile_id, video_id) or {}
        request = job.get("processing") or {}
        same_input = os.path.normcase(str(request.get("input_path") or "")) == os.path.normcase(input_path)

        if same_input and request.get("state") == "done" and os.path.isfile(str(request.get("output_path") or "")):
            return str(request["output_path"])

        if not (same_input and request.get("state") in {"queued", "running"}):
            request = self.jobs.request_processing(
                profile_id,
                video_id,
                {
                    "request_id": uuid.uuid4().hex,
                    "preset_id": settings["preset_id"],
                    "preset_name": settings["preset_name"],
                    "input_path": input_path,
                    "output_dir": processing_output_dir(profile_id),
                    "batch_id": "",
                },
            )
            logger.info(
                "[Profile %s] Video %s chờ bộ xử lý (%s).",
                profile_id,
                video_id,
                settings["preset_name"] or "cài đặt gần nhất",
            )
        else:
            # Coming back to a request that is still open (Relay restarted): the job reads "processing" again.
            self.jobs.set_status(profile_id, video_id, "processing")
        return self._wait(profile_id, video_id, str(request["request_id"]), stop_event)

    def _wait(self, profile_id: str, video_id: str, request_id: str, stop_event) -> str:
        offline_since: float | None = None
        last_stale_check = self.clock()
        while True:
            if stop_event is not None and stop_event.is_set():
                raise InterruptedError("Profile đã dừng khi đang chờ xử lý video.")

            job = self.jobs.get_job(profile_id, video_id) or {}
            request = job.get("processing") or {}
            if not job or job.get("dismissed_at") or job.get("status") in {"cancelled", "ignored"}:
                self.jobs.update_processing(profile_id, video_id, request_id, state="cancelled")
                raise ProcessingCancelled("Video đã bị hủy khi đang xử lý.")
            if request.get("request_id") != request_id:
                raise ProcessingCancelled("Yêu cầu xử lý đã được thay bằng yêu cầu khác.")

            state = request.get("state")
            if state == "done":
                output = str(request.get("output_path") or "")
                if not os.path.isfile(output):
                    raise ProcessingFailed("Bộ xử lý báo xong nhưng không thấy tệp kết quả.")
                return output
            if state == "failed":
                raise ProcessingFailed(str(request.get("message") or "Bộ xử lý báo lỗi."))

            now = self.clock()
            if now - last_stale_check >= STALE_CHECK_SECONDS:
                last_stale_check = now
                self.jobs.requeue_stale_processing(STALE_AFTER_SECONDS)

            if self.registry.status()["online"]:
                offline_since = None
            else:
                offline_since = now if offline_since is None else offline_since
                if now - offline_since >= OFFLINE_GIVE_UP_SECONDS:
                    message = "Chưa có bộ xử lý video nào kết nối với Relay. Hãy mở DynaCut rồi bấm Thử lại."
                    self.jobs.update_processing(profile_id, video_id, request_id, state="failed", message=message)
                    raise ProcessingFailed(message)

            if stop_event is not None:
                if stop_event.wait(self.poll_seconds):
                    raise InterruptedError("Profile đã dừng khi đang chờ xử lý video.")
            else:
                time.sleep(self.poll_seconds)
