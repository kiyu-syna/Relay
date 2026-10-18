"""Where an outside processor (DynaCut) takes videos from Relay and hands the finished ones back."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, Field

from application.processing import processor_registry
from application.processing.external_processing import STALE_AFTER_SECONDS


class HeartbeatPayload(BaseModel):
    processor_id: str = Field(min_length=1, max_length=80)
    name: str = Field(default="", max_length=80)
    presets: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    # Requests the processor is working on right now.
    active: list[str] = Field(default_factory=list, max_length=20)


class ClaimPayload(BaseModel):
    processor_id: str = Field(min_length=1, max_length=80)


class RequestRef(BaseModel):
    profile_id: str = Field(min_length=1, max_length=64)
    video_id: str = Field(min_length=1, max_length=64)
    request_id: str = Field(min_length=1, max_length=64)


class ProgressPayload(RequestRef):
    step: str = Field(default="", max_length=40)
    progress: float = Field(default=0, ge=0, le=100)
    message: str = Field(default="", max_length=300)
    batch_id: str = Field(default="", max_length=64)


class CompletePayload(RequestRef):
    output_path: str = Field(min_length=1, max_length=1024)


class FailPayload(RequestRef):
    message: str = Field(default="", max_length=600)


def register_routes(app, context, protected) -> None:
    jobs = context.jobs

    def live_request(payload: RequestRef) -> dict:
        job = jobs.get_job(payload.profile_id, payload.video_id) or {}
        request = job.get("processing") or {}
        if not job or request.get("request_id") != payload.request_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy yêu cầu xử lý.")
        return request

    @app.post("/api/processing/heartbeat", dependencies=protected)
    def processing_heartbeat(payload: HeartbeatPayload) -> dict:
        processor_registry.report(payload.processor_id, payload.name, payload.presets)
        return {"ok": True, "cancel": jobs.touch_processing(payload.active)}

    @app.get("/api/processing/status", dependencies=protected)
    def processing_status() -> dict:
        return {**processor_registry.status(), **jobs.processing_counts()}

    @app.post("/api/processing/claim", dependencies=protected)
    def processing_claim(payload: ClaimPayload) -> dict:
        jobs.requeue_stale_processing(STALE_AFTER_SECONDS)
        # Rendering waits while videos are being published, so the two never fight over the machine.
        if jobs.has_uploading_jobs():
            return {"job": None, "reason": "uploading"}
        return {"job": jobs.claim_processing(payload.processor_id), "reason": ""}

    @app.post("/api/processing/progress", dependencies=protected)
    def processing_progress(payload: ProgressPayload) -> dict:
        live_request(payload)
        fields: dict[str, Any] = {
            "step": payload.step,
            "progress": payload.progress,
            "message": payload.message,
        }
        if payload.batch_id:
            fields["batch_id"] = payload.batch_id
        jobs.update_processing(payload.profile_id, payload.video_id, payload.request_id, **fields)
        return {"ok": True}

    @app.post("/api/processing/complete", dependencies=protected)
    def processing_complete(payload: CompletePayload) -> dict:
        request = live_request(payload)
        output = Path(payload.output_path)
        folder = Path(str(request.get("output_dir") or ""))
        try:
            inside = output.resolve().is_relative_to(folder.resolve())
        except (OSError, ValueError):
            inside = False
        if not inside or not output.is_file():
            raise HTTPException(status_code=400, detail="Tệp kết quả không nằm trong thư mục xử lý của Relay.")
        jobs.update_processing(
            payload.profile_id,
            payload.video_id,
            payload.request_id,
            state="done",
            output_path=str(output),
            step="done",
            progress=100,
            message="",
        )
        return {"ok": True}

    @app.post("/api/processing/fail", dependencies=protected)
    def processing_fail(payload: FailPayload) -> dict:
        live_request(payload)
        jobs.update_processing(
            payload.profile_id,
            payload.video_id,
            payload.request_id,
            state="failed",
            message=payload.message or "Xử lý video thất bại.",
        )
        return {"ok": True}
