"""Videos from Discovery that DynaCut edits: the page asks for them, DynaCut reports on them."""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, Field


class CreatePayload(BaseModel):
    video_ids: list[str] = Field(default_factory=list, max_length=50)


class ReportPayload(BaseModel):
    status: str = Field(default="", max_length=20)
    message: str = Field(default="", max_length=300)
    videos: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    panel_url: str | None = Field(default=None, max_length=600)
    runner_url: str | None = Field(default=None, max_length=600)


def _guard(operation):
    try:
        return operation()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


def register_routes(app, context, protected) -> None:
    @app.get("/api/edit-batches", dependencies=protected)
    def edit_batches() -> dict:
        return {"batches": context.edits.list()}

    @app.post("/api/edit-batches", dependencies=protected, status_code=201)
    def edit_create(payload: CreatePayload) -> dict:
        return _guard(lambda: context.edits.create(payload.video_ids))

    @app.post("/api/edit-batches/{batch_id}/open", dependencies=protected)
    def edit_open(batch_id: str) -> dict:
        _guard(lambda: context.edits.open(batch_id))
        return {"ok": True}

    @app.post("/api/edit-batches/{batch_id}/start", dependencies=protected)
    def edit_start(batch_id: str) -> dict:
        _guard(lambda: context.edits.start(batch_id))
        return {"ok": True}

    @app.delete("/api/edit-batches/{batch_id}", dependencies=protected)
    def edit_remove(batch_id: str) -> dict:
        _guard(lambda: context.edits.remove(batch_id))
        return {"ok": True}

    @app.delete("/api/edit-batches/{batch_id}/videos/{video_id}", dependencies=protected)
    def edit_remove_video(batch_id: str, video_id: str) -> dict:
        _guard(lambda: context.edits.remove_video(batch_id, video_id))
        return {"ok": True}

    @app.get("/api/edit-batches/{batch_id}/handoff", dependencies=protected)
    def edit_handoff(batch_id: str) -> dict:
        return _guard(lambda: context.edits.handoff(batch_id))

    @app.post("/api/edit-batches/{batch_id}/report", dependencies=protected)
    def edit_report(batch_id: str, payload: ReportPayload) -> dict:
        _guard(lambda: context.edits.report(
            batch_id, payload.status, payload.videos, payload.message, payload.panel_url, payload.runner_url
        ))
        return {"ok": True}
