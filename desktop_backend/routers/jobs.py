import re
from pathlib import Path

from fastapi import HTTPException, Query
from fastapi.responses import FileResponse

from core.runtime_paths import profile_state_dir
from desktop_backend.schemas import JobActionPayload, JobCaptionPayload
from services.publishing.video_thumbnail import thumbnail_for

_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_VIDEO_SUFFIXES = {".mp4", ".m4v", ".mov", ".webm"}
_IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}


def downloaded_video(context, profile_id: str, video_id: str, *, job: dict | None = None) -> Path | None:
    """The downloaded file of a queue job, only when it still exists on disk."""
    if not (_ID_PATTERN.match(profile_id) and _ID_PATTERN.match(video_id)):
        return None
    if job is None:
        job = context.jobs.get_job(profile_id, video_id) or {}
    raw = str(job.get("download_path") or "").strip()
    if not raw:
        return None
    path = Path(raw)
    if path.suffix.lower() not in _VIDEO_SUFFIXES | set(_IMAGE_TYPES) or not path.is_file():
        return None
    return path


def register_routes(
    app, context, protected, *, _apply_job_source_display_names, media_protected=None
) -> None:
    media_protected = media_protected if media_protected is not None else protected

    @app.get("/api/jobs", dependencies=protected)
    def jobs(
        profile_id: str | None = None,
        include_terminal: bool = True,
        exclude_batches: bool = False,
        limit: int = Query(default=150, ge=1, le=500),
    ) -> dict:
        rows = context.jobs.list_jobs(
            profile_id=str(profile_id) if profile_id else None,
            include_terminal=include_terminal,
        )
        if exclude_batches:
            # Publish Center tasks are followed in the Publish Center queue.
            rows = [job for job in rows if not job.get("batch_id")]
        _apply_job_source_display_names(rows)
        rows.sort(key=lambda job: str(job.get("updated_at") or ""), reverse=True)
        shown = rows[:limit]
        for row in shown:
            row["media_available"] = (
                downloaded_video(context, str(row.get("profile_id") or ""), str(row.get("video_id") or ""))
                is not None
            )
        return {"jobs": shown, "total": len(rows)}

    @app.get("/api/jobs/media/{profile_id}/{video_id}/thumbnail", dependencies=media_protected)
    def job_thumbnail(profile_id: str, video_id: str):
        video = downloaded_video(context, profile_id, video_id)
        if video is None:
            raise HTTPException(status_code=404, detail="Video chưa được tải về hoặc đã bị xóa.")
        if image_type := _IMAGE_TYPES.get(video.suffix.lower()):
            return FileResponse(video, media_type=image_type, headers={"Cache-Control": "private, max-age=3600"})
        thumbnail = thumbnail_for(video, profile_state_dir() / "thumbnails")
        if thumbnail is None:
            raise HTTPException(status_code=404, detail="Không tạo được ảnh bìa cho video này.")
        return FileResponse(thumbnail, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/api/jobs/media/{profile_id}/{video_id}/video", dependencies=media_protected)
    def job_video(profile_id: str, video_id: str):
        video = downloaded_video(context, profile_id, video_id)
        if video is None:
            raise HTTPException(status_code=404, detail="Video chưa được tải về hoặc đã bị xóa.")
        return FileResponse(video, media_type="video/mp4" if video.suffix.lower() != ".webm" else "video/webm")

    @app.post("/api/jobs/caption", dependencies=protected)
    def update_job_caption(payload: JobCaptionPayload) -> dict:
        try:
            job = context.jobs.update_caption(payload.profile_id, payload.video_id, payload.caption)
        except KeyError:
            raise HTTPException(status_code=404, detail="Không tìm thấy video trong hàng đợi.")
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return {"ok": True, "job": job}

    @app.post("/api/jobs/retry", dependencies=protected)
    def retry_job(payload: JobActionPayload) -> dict:
        job = context.jobs.retry_job(payload.profile_id, payload.video_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Video job not found")
        return {"ok": True, "job": job}

    @app.post("/api/jobs/cancel", dependencies=protected)
    def cancel_job(payload: JobActionPayload) -> dict:
        job = context.jobs.cancel_job(
            payload.profile_id,
            payload.video_id,
            reason="Người dùng hủy video từ giao diện desktop.",
        )
        if job is None:
            raise HTTPException(status_code=404, detail="Video job not found")
        return {"ok": True, "job": job}

    @app.post("/api/jobs/delete", dependencies=protected)
    def delete_job(payload: JobActionPayload) -> dict:
        try:
            job = context.jobs.dismiss_job(
                payload.profile_id,
                payload.video_id,
                reason="Người dùng xóa video khỏi hàng đợi desktop.",
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        if job is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy video trong hàng đợi.")
        return {"ok": True, "job": job}

    @app.post("/api/jobs/reset", dependencies=protected)
    def reset_jobs() -> dict:
        try:
            result = context.jobs.dismiss_jobs(
                reason="Người dùng reset toàn bộ hàng đợi video từ giao diện desktop.",
                # Publish Center batches (scheduled posts) are cleared from the Publish Center only.
                keep_batches=True,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return {"ok": True, **result}
