"""Shared lifecycle of an async uploader.

Every browser uploader repeats the same frame: validate the file, log numbered steps for the live view, connect to
the profile's browser, open a tab, watch it, run the platform's steps, record a diagnostic on failure, tell
"failed" from "sent but not confirmed", close the tab and delete temporary files. ``AsyncUploader`` owns that
frame; a platform only writes ``publish``.

Outcome contract (the same the pipeline already understands):

* ``upload`` returns True when the platform confirmed the post, False when it failed (the reason is in
  ``profile[UPLOAD_ERROR_KEY]``);
* ``UploadSkipped`` / ``UploadLimitReached`` pass through untouched;
* once ``ctx.mark_submitted()`` has run, any later failure or missing confirmation raises ``UploadUnconfirmed``:
  the post may exist, so it must not be retried blindly.
"""
from __future__ import annotations

import asyncio
import os
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import core.config as config
from core.utils import logger
from profile_automation.uploaders.base_uploader import (
    POST_URL_KEY,
    UPLOAD_ERROR_KEY,
    BaseUploader,
    UploadLimitReached,
    UploadSkipped,
    UploadUnconfirmed,
)
from profile_automation.uploaders.upload_log import log_upload_section
from profile_automation.watchers.douyin_video import DouyinVideo
from services.browser import live_view
from services.browser.async_browser import connected_browser_profile
from services.browser.browser_profile_service import browser_profile_label
from services.runtime.workload_coordinator import WorkloadCancelled
from services.integrations.diagnostic_artifact_service import (
    arecord_browser_diagnostic,
    attach_async_response_trace,
)

CONFIRMATION_SENT_UNREAD = ""  # ``publish`` returns this when the post was sent but nothing confirmed it


@dataclass(eq=False)
class UploadContext:
    platform: str
    label: str
    video_path: str
    video: DouyinVideo
    profile: dict
    profile_id: str
    video_id: str
    total_steps: int
    started_at: float = field(default_factory=time.monotonic)
    page: Any = None
    session: Any = None
    response_trace: dict = field(default_factory=dict)
    submitted: bool = False
    diagnostic_recorded: bool = False
    temp_files: list = field(default_factory=list)

    @property
    def config(self) -> dict:
        return self.profile.get(self.platform) or {}

    def progress(self, step: int, message: str, *args, level: str = "info") -> None:
        live_view.note(step, message, args, level=level)
        getattr(logger, level)(
            f"[Đăng {self.label}][Profile %s][Video %s][Bước {step}/{self.total_steps} · +%ds] {message}",
            self.profile_id,
            self.video_id,
            int(time.monotonic() - self.started_at),
            *args,
        )

    def mark_submitted(self) -> None:
        """Call right before the click that publishes. From here on a failure is "unconfirmed", not "failed"."""
        self.submitted = True

    def set_post_url(self, url: str) -> None:
        if url:
            self.profile[POST_URL_KEY] = str(url)

    def caption(self) -> str:
        """The post text: the translated/AI caption of this run, or the original description."""
        if self.profile.get("_runtime_use_original_desc", False) or self.config.get("use_original_desc", False):
            return str(self.video.desc or "").strip()
        return str(self.profile.get("_runtime_caption") or self.video.desc or "").strip()


class AsyncUploader(BaseUploader):
    platform = ""
    label = ""
    entry_url = ""
    total_steps = 6

    # ── hooks ──────────────────────────────────────────────────────────────────────────────────────
    def validate(self, ctx: UploadContext) -> None:
        """Raise ``UploadSkipped`` (this video can never go to this platform) or ``ValueError`` (bad input)."""

    async def prepare(self, ctx: UploadContext) -> str:
        """Return the file to upload. Temporary files go in ``ctx.temp_files`` and are deleted afterwards."""
        return ctx.video_path

    async def publish(self, ctx: UploadContext, upload_path: str) -> str:
        """Drive ``ctx.page`` to publish. Return a confirmation text, or "" when sent but not confirmed."""
        raise NotImplementedError

    # ── frame ──────────────────────────────────────────────────────────────────────────────────────
    async def upload(self, video_path: str, video: DouyinVideo, profile: dict) -> bool:
        profile_id = str(profile.get("id", "1"))
        live_view.begin(self.platform, profile_id, self.total_steps)
        succeeded = False
        unconfirmed = False
        error = ""
        profile.pop(UPLOAD_ERROR_KEY, None)
        profile.pop(POST_URL_KEY, None)
        try:
            succeeded = await self._run(video_path, video, profile)
            return succeeded
        except Exception as exc:
            error = str(exc)
            unconfirmed = isinstance(exc, UploadUnconfirmed) and not isinstance(exc, UploadLimitReached)
            raise
        finally:
            live_view.finish(bool(succeeded), error=error or str(profile.get(UPLOAD_ERROR_KEY) or ""),
                             unconfirmed=unconfirmed,
                             post_url=str(profile.get(POST_URL_KEY) or ""))

    async def _run(self, video_path: str, video: DouyinVideo, profile: dict) -> bool:
        ctx = UploadContext(
            platform=self.platform,
            label=self.label,
            video_path=video_path,
            video=video,
            profile=profile,
            profile_id=str(profile.get("id", "1")),
            video_id=str(video.aweme_id),
            total_steps=self.total_steps,
        )
        browser_id = str(ctx.config.get("gemlogin_profile_id") or ctx.profile_id).strip()
        try:
            size_mb = os.path.getsize(video_path) / (1024 * 1024)
        except OSError:
            size_mb = 0
        log_upload_section(self.label, ctx.profile_id, ctx.video_id, "Bắt đầu")
        logger.info(
            "[Đăng %s][Profile %s][Video %s] THÔNG TIN | tệp=%s | dung lượng=%.1f MB | trình duyệt=%s",
            self.label,
            ctx.profile_id,
            ctx.video_id,
            Path(video_path).name,
            size_mb,
            browser_profile_label(browser_id, profile),
        )

        ctx.progress(1, "Kiểm tra tệp đầu vào.")
        if not os.path.isfile(video_path):
            profile[UPLOAD_ERROR_KEY] = f"Không tìm thấy tệp video: {video_path}"
            logger.error("[Đăng %s][Profile %s][Video %s] THẤT BẠI | không tìm thấy tệp=%s",
                         self.label, ctx.profile_id, ctx.video_id, video_path)
            log_upload_section(self.label, ctx.profile_id, ctx.video_id, "Kết thúc", status="Thất bại", level="error")
            return False
        try:
            self.validate(ctx)
        except UploadSkipped as exc:
            self._log_end(ctx, "Bỏ qua", "warning", f"BỎ QUA | lý do={exc}")
            raise
        except ValueError as exc:
            profile[UPLOAD_ERROR_KEY] = str(exc)
            self._log_end(ctx, "Thất bại", "error", f"THẤT BẠI ở bước kiểm tra | lỗi={exc}")
            return False

        confirmation = ""
        succeeded = False
        stack = AsyncExitStack()
        try:
            try:
                upload_path = await self.prepare(ctx)
            except (UploadSkipped, UploadLimitReached, WorkloadCancelled):
                raise
            except Exception as exc:
                profile[UPLOAD_ERROR_KEY] = str(exc)
                self._log_end(ctx, "Thất bại", "error", f"THẤT BẠI ở bước chuẩn bị tệp | lỗi={exc}")
                return False

            ctx.progress(2, "Đang kết nối trình duyệt %s.", browser_profile_label(browser_id, profile))
            session = await stack.enter_async_context(
                connected_browser_profile(browser_id, config.API_URL, profile_config=profile)
            )
            ctx.session = session
            ctx.page = await session.new_page()
            live_view.watch(ctx.page, f"{self.platform}_{ctx.profile_id}")
            ctx.response_trace = attach_async_response_trace(ctx.page)
            try:
                await ctx.page.emulate_media(color_scheme="light", reduced_motion="reduce")
            except Exception as exc:
                logger.debug("Không thể cố định giao diện %s: %s", self.label, exc)

            confirmation = await self.publish(ctx, upload_path)
            succeeded = True
        except (UploadSkipped, UploadLimitReached) as exc:
            skipped = isinstance(exc, UploadSkipped)
            self._log_end(
                ctx,
                "Bỏ qua" if skipped else "Đạt giới hạn",
                "warning",
                ("BỎ QUA" if skipped else "ĐẠT GIỚI HẠN ĐĂNG") + f" | {exc}",
            )
            raise
        except WorkloadCancelled:
            # A stopped job is neither a failure nor an unconfirmed post: the pipeline decides what it means.
            self._log_end(ctx, "Đã hủy", "warning", "ĐÃ HỦY")
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            profile[UPLOAD_ERROR_KEY] = str(exc)
            logger.exception(
                "[Đăng %s][Profile %s][Video %s] THẤT BẠI sau %.1f giây | lỗi=%s",
                self.label, ctx.profile_id, ctx.video_id, time.monotonic() - ctx.started_at, exc,
            )
            await self._record_diagnostic(ctx, exc)
            if ctx.submitted:
                self._log_end(ctx, "Chưa xác nhận", "warning", "")
                raise UploadUnconfirmed(
                    f"Đã bấm đăng lên {self.label} nhưng gặp lỗi sau đó ({exc}); "
                    "hãy kiểm tra trên nền tảng xem bài đã lên chưa trước khi thử lại."
                ) from exc
        finally:
            await self._close_page(ctx)
            try:
                await stack.aclose()
            except Exception:
                logger.debug("Không đóng sạch phiên trình duyệt %s.", self.label, exc_info=True)
            for temp in ctx.temp_files:
                try:
                    Path(temp).unlink(missing_ok=True)
                    logger.info("[Profile %s] Đã xóa tệp tạm: %s", ctx.profile_id, temp)
                except OSError as exc:
                    logger.warning("Không thể xóa tệp tạm %s: %s", temp, exc)

        if not succeeded:
            self._log_end(ctx, "Thất bại", "error", "")
            return False
        if confirmation:
            logger.info(
                "[Đăng %s][Profile %s][Video %s] HOÀN TẤT THÀNH CÔNG sau %.1f giây | xác nhận=%s",
                self.label, ctx.profile_id, ctx.video_id, time.monotonic() - ctx.started_at, confirmation,
            )
            log_upload_section(self.label, ctx.profile_id, ctx.video_id, "Kết thúc", status="Thành công")
            return True
        log_upload_section(
            self.label, ctx.profile_id, ctx.video_id, "Kết thúc", status="Chưa xác nhận", level="warning"
        )
        await self._record_diagnostic(ctx, RuntimeError(f"{self.label} không xác nhận đã đăng."), page=None)
        raise UploadUnconfirmed(
            f"{self.label} đã nhận thao tác đăng nhưng không xác nhận; chưa thể kết luận bài đã được đăng."
        )

    # ── helpers ────────────────────────────────────────────────────────────────────────────────────
    def _log_end(self, ctx: UploadContext, status: str, level: str, detail: str) -> None:
        if detail:
            getattr(logger, level)(
                "[Đăng %s][Profile %s][Video %s] %s sau %.1f giây",
                self.label, ctx.profile_id, ctx.video_id, detail, time.monotonic() - ctx.started_at,
            )
        log_upload_section(self.label, ctx.profile_id, ctx.video_id, "Kết thúc", status=status, level=level)

    async def _record_diagnostic(self, ctx: UploadContext, error: BaseException, *, page: Any = ...) -> None:
        if ctx.diagnostic_recorded:
            return
        ctx.diagnostic_recorded = True
        try:
            await arecord_browser_diagnostic(
                page=ctx.page if page is ... else page,
                profile_id=ctx.profile_id,
                video_id=ctx.video_id,
                platform=self.platform,
                error=error,
                url=self.entry_url,
                last_response=ctx.response_trace,
            )
        except Exception:
            logger.debug("Không ghi được chẩn đoán %s.", self.label, exc_info=True)

    async def _close_page(self, ctx: UploadContext) -> None:
        page, ctx.page = ctx.page, None
        if page is None:
            return
        try:
            await live_view.astop()  # last picture while the page still exists
        except Exception:
            pass
        try:
            if not page.is_closed():
                await page.close()
        except Exception:
            pass


UPLOAD_URL_KEYWORDS = (
    "upload", "rupload", "media/upload", "chunk", "vod", "transcode", "video-upload", "googleapis.com/upload",
)


class UploadWatch:
    """Tells a slow upload from a stuck one: it counts upload-looking requests and DOM progress pulses.

    ``reason()`` is "" while the upload is alive, "stalled" after ``stall_seconds`` without any sign of life,
    and "hard_cap" after ``hard_cap_seconds`` in total.
    """

    def __init__(self, page, *, hard_cap_seconds: float, stall_seconds: float = 240.0):
        self._page = page
        self.hard_cap = float(hard_cap_seconds)
        self.stall = float(stall_seconds)
        self.started_at = time.monotonic()
        self.last_activity = self.started_at
        self.last_label = ""
        self._handler = self._on_request
        try:
            page.on("request", self._handler)
        except Exception:
            self._handler = None

    def _on_request(self, request) -> None:
        try:
            url = str(request.url or "").lower()
            if request.method in {"POST", "PUT", "PATCH"} and any(key in url for key in UPLOAD_URL_KEYWORDS):
                self.pulse()
        except Exception:
            pass

    def pulse(self, label: str = "") -> None:
        self.last_activity = time.monotonic()
        if label:
            self.last_label = label

    def elapsed(self) -> float:
        return time.monotonic() - self.started_at

    def reason(self) -> str:
        now = time.monotonic()
        if now - self.started_at >= self.hard_cap:
            return "hard_cap"
        if now - self.last_activity >= self.stall:
            return "stalled"
        return ""

    def detach(self) -> None:
        if self._handler is not None:
            try:
                self._page.remove_listener("request", self._handler)
            except Exception:
                pass
            self._handler = None


def upload_budget(file_size_bytes: int, *, floor: float = 300.0, ceiling: float = 1800.0) -> float:
    """Hard cap in seconds for sending ``file_size_bytes``: 8 s per MB (about 1 Mbit/s), within the bounds."""
    megabytes = max(0.0, file_size_bytes / (1024 * 1024))
    return max(floor, min(ceiling, floor + megabytes * 8.0))
