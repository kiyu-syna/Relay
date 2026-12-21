"""Topic discovery: search Douyin by topic and hand chosen videos to the Publish page."""
from __future__ import annotations

import unicodedata

from fastapi import HTTPException
from pydantic import BaseModel, Field

from application.discovery.translate import TranslationRefused, translate_one
from application.publishing.manual_publish_service import ManualPublishTarget
from desktop_backend.schemas import DouyinSelectionPublishPayload


class SettingsPayload(BaseModel):
    profile_id: str | None = Field(default=None, max_length=64)
    keywords: list[str] | None = Field(default=None, max_length=30)
    auto_enabled: bool | None = None
    search_hours: float | None = None
    tab: str | None = Field(default=None, max_length=10)
    sort_type: int | None = None
    publish_time: int | None = None
    duration: int | None = None
    scope: int | None = None
    content: int | None = None
    skip_seen: bool | None = None


class RunPayload(BaseModel):
    action: str = Field(min_length=1, max_length=20)


class TranslateKeywordPayload(BaseModel):
    keyword: str = Field(min_length=1, max_length=60)


class SendPayload(BaseModel):
    video_ids: list[str] = Field(min_length=1, max_length=50)


def _guard(operation):
    try:
        return operation()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


def register_routes(app, context, protected) -> None:
    @app.get("/api/discovery", dependencies=protected)
    def discovery_snapshot() -> dict:
        return context.discovery.snapshot()

    # Asked for one video at a time: sending every link with the polled list would be too heavy.
    @app.get("/api/discovery/videos/{video_id}/play-urls", dependencies=protected)
    def discovery_play_urls(video_id: str) -> dict:
        return {"urls": _guard(lambda: context.discovery.play_urls(video_id))}

    @app.post("/api/discovery/saved/{video_id}", dependencies=protected, status_code=202)
    def discovery_keep(video_id: str) -> dict:
        _guard(lambda: context.discovery.keep(video_id))
        return {"ok": True}

    @app.delete("/api/discovery/saved/{video_id}", dependencies=protected)
    def discovery_forget(video_id: str) -> dict:
        _guard(lambda: context.discovery.forget(video_id))
        return {"ok": True}

    @app.put("/api/discovery/settings", dependencies=protected)
    def discovery_settings(payload: SettingsPayload) -> dict:
        changes = payload.model_dump(exclude_none=True)
        return {"settings": _guard(lambda: context.discovery.update_settings(changes))}

    @app.post("/api/discovery/translate-keyword", dependencies=protected)
    def discovery_translate_keyword(payload: TranslateKeywordPayload) -> dict:
        keyword = payload.keyword.strip()
        if not keyword:
            raise HTTPException(status_code=400, detail="Từ khóa không được để trống.")
        if not any(unicodedata.name(char, "").startswith("LATIN") for char in keyword):
            return {"keyword": keyword}
        try:
            translated = translate_one(f"Từ khóa tìm kiếm: {keyword}", "zh-CN")
        except TranslationRefused as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        translated = (
            translated.rsplit("：", 1)[-1].rsplit(":", 1)[-1].strip()
            if ":" in translated or "：" in translated
            else ""
        )
        if not translated:
            raise HTTPException(status_code=503, detail="Dịch vụ dịch không trả về từ khóa.")
        return {"keyword": translated}

    @app.post("/api/discovery/run", dependencies=protected, status_code=202)
    def discovery_run(payload: RunPayload) -> dict:
        _guard(lambda: context.discovery.run(payload.action))
        return {"ok": True}

    @app.post("/api/discovery/stop", dependencies=protected)
    def discovery_stop() -> dict:
        _guard(context.discovery.stop)
        return {"ok": True}

    @app.post("/api/discovery/publish", dependencies=protected, status_code=202)
    def discovery_publish(payload: DouyinSelectionPublishPayload) -> dict:
        targets = tuple(ManualPublishTarget(profile_id=target.profile_id, platforms=tuple(target.platforms), youtube_video_type=target.youtube_video_type or "") for target in payload.targets)
        items = [item.model_dump() for item in payload.items]
        session = _guard(lambda: context.discovery.publish(items, targets, payload.batch_name))
        # The window the video was published from follows this download.
        return {"ok": True, "session_id": session["id"]}

    @app.post("/api/discovery/send-to-publish", dependencies=protected, status_code=201)
    def discovery_send(payload: SendPayload) -> dict:
        session = _guard(lambda: context.discovery.send_to_publish(payload.video_ids))
        return {"ok": True, "count": session.get("selected_count", len(payload.video_ids))}
