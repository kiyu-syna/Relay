from fastapi import HTTPException, Query

from desktop_backend.routers.jobs import downloaded_video
from desktop_backend.schemas import (
    DouyinSelectionCreatePayload,
    DouyinSelectionPublishPayload,
    JobActionPayload,
    JobSchedulePayload,
    ManualPublishPayload,
    PostRemovalPayload,
    PublisherReadyCheckPayload,
)
from application.publishing.manual_publish_service import ManualPublishItem, ManualPublishRequest, ManualPublishTarget
from application.publishing.post_removal_service import PostRemovalService
from services.browser import live_view


def register_routes(app, context, protected) -> None:
    @app.get("/api/publisher/live", dependencies=protected)
    def publisher_live(wall: bool = False) -> dict:
        return {"shots": live_view.look_at_all() if wall else live_view.snapshot()}

    @app.get("/api/publisher/live/{name}", dependencies=protected)
    def publisher_live_enlarged(name: str) -> dict:
        return {"shot": live_view.look(name)}

    @app.post(
        "/api/publisher/douyin-selections",
        dependencies=protected,
        status_code=201,
    )
    def publisher_create_douyin_selection(
        payload: DouyinSelectionCreatePayload,
    ) -> dict:
        try:
            session = context.douyin_selections.create(payload.source_url)
            return {"ok": True, "session": session}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get(
        "/api/publisher/douyin-selections/active",
        dependencies=protected,
    )
    def publisher_active_douyin_selection() -> dict:
        return {"session": context.douyin_selections.active()}

    @app.get(
        "/api/publisher/douyin-selections/{session_id}",
        dependencies=protected,
    )
    def publisher_douyin_selection(session_id: str) -> dict:
        session = context.douyin_selections.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy bản nháp Douyin.")
        return {"session": session}

    @app.delete(
        "/api/publisher/douyin-selections/{session_id}",
        dependencies=protected,
    )
    def publisher_cancel_douyin_selection(session_id: str) -> dict:
        try:
            session = context.douyin_selections.cancel(session_id)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        if session is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên chọn Douyin.")
        return {"ok": True, "session": session}

    @app.post(
        "/api/publisher/douyin-selections/{session_id}/publish",
        dependencies=protected,
        status_code=202,
    )
    def publisher_submit_douyin_selection(
        session_id: str,
        payload: DouyinSelectionPublishPayload,
    ) -> dict:
        try:
            session = context.douyin_selections.submit(
                session_id,
                batch_name=payload.batch_name,
                hold_unscheduled=payload.hold_unscheduled,
                items=[item.model_dump() for item in payload.items],
                targets=tuple(
                    ManualPublishTarget(
                        profile_id=target.profile_id,
                        platforms=tuple(target.platforms),
                        youtube_video_type=target.youtube_video_type or "",
                    )
                    for target in payload.targets
                ),
            )
            return {"ok": True, "session": session}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.get("/api/publisher/profiles", dependencies=protected)
    def publisher_profiles() -> dict:
        return {"profiles": context.manual_publish.list_profiles()}

    @app.get("/api/publisher/jobs", dependencies=protected)
    def publisher_jobs(limit: int = Query(default=100, ge=1, le=500)) -> dict:
        result = context.manual_publish.list_jobs(limit=limit)
        for row in result.get("jobs") or []:
            row["media_available"] = (
                downloaded_video(
                    context, str(row.get("profile_id") or ""), str(row.get("video_id") or ""), job=row
                )
                is not None
            )
        return result

    @app.post("/api/publisher/jobs/schedule", dependencies=protected)
    def publisher_reschedule(payload: JobSchedulePayload) -> dict:
        try:
            job = context.manual_publish.reschedule(
                payload.profile_id,
                payload.video_id,
                payload.scheduled_at,
                publish_now=payload.publish_now,
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Không tìm thấy video trong Trung tâm đăng.")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return {"ok": True, "job": job}

    @app.get("/api/publisher/readiness", dependencies=protected)
    def publisher_readiness() -> dict:
        return context.manual_publish.readiness_snapshot()

    @app.post("/api/publisher/readiness/refresh", dependencies=protected, status_code=202)
    def publisher_refresh_readiness(payload: PublisherReadyCheckPayload) -> dict:
        try:
            return context.manual_publish.refresh_readiness(
                tuple(
                    ManualPublishTarget(
                        profile_id=target.profile_id,
                        platforms=tuple(target.platforms),
                    )
                    for target in payload.targets
                ),
                force=payload.force,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/publisher/jobs", dependencies=protected, status_code=202)
    def publisher_submit(payload: ManualPublishPayload) -> dict:
        try:
            return context.manual_publish.submit(
                ManualPublishRequest(
                    file_paths=tuple(payload.file_paths),
                    caption=payload.caption,
                    batch_name=payload.batch_name,
                    hold_unscheduled=payload.hold_unscheduled,
                    items=tuple(
                        ManualPublishItem(
                            file_path=item.file_path,
                            caption=item.caption,
                            scheduled_at=item.scheduled_at,
                            cover_path=item.cover_path,
                            youtube_title=item.youtube_title,
                            image_paths=tuple(item.image_paths),
                        )
                        for item in payload.items
                    ),
                    targets=tuple(
                        ManualPublishTarget(
                            profile_id=target.profile_id,
                            platforms=tuple(target.platforms),
                            youtube_video_type=target.youtube_video_type or "",
                        )
                        for target in payload.targets
                    ),
                )
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    post_removal = PostRemovalService(context.manual_publish.ingest.profiles, context.jobs)
    post_removal.recover()

    @app.post("/api/publisher/posts/delete", dependencies=protected, status_code=202)
    def publisher_delete_post(payload: PostRemovalPayload) -> dict:
        try:
            job = post_removal.start(payload.profile_id, payload.video_id, payload.platform)
        except KeyError:
            raise HTTPException(status_code=404, detail="Không tìm thấy bài trong hàng đợi.")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return {"ok": True, "job": job}

    @app.post("/api/publisher/jobs/retry", dependencies=protected)
    def publisher_retry(payload: JobActionPayload) -> dict:
        try:
            job = context.manual_publish.retry(payload.profile_id, payload.video_id)
        except (FileNotFoundError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        if job is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy video Publish Center.")
        return {"ok": True, "job": job}

    @app.post("/api/publisher/jobs/cancel", dependencies=protected)
    def publisher_cancel(payload: JobActionPayload) -> dict:
        job = context.manual_publish.cancel(payload.profile_id, payload.video_id)
        if job is None:
            raise HTTPException(status_code=409, detail="Video đang được xử lý hoặc không thể hủy.")
        return {"ok": True, "job": job}

    @app.post("/api/publisher/jobs/delete", dependencies=protected)
    def publisher_delete(payload: JobActionPayload) -> dict:
        try:
            job = context.manual_publish.delete(payload.profile_id, payload.video_id)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        if job is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy video Publish Center.")
        return {"ok": True, "job": job}

    @app.post("/api/publisher/jobs/reset", dependencies=protected)
    def publisher_reset_jobs() -> dict:
        try:
            result = context.manual_publish.reset_jobs()
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return {"ok": True, **result}
