from __future__ import annotations

import asyncio

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import douyin, threads_video
from .job_dispatcher import JobCapacityError
from .video_download import VideoDownloadCancelled, VideoDownloadError, VideoDownloadService, default_directory


class VideoLinkPayload(BaseModel):
    url: str = Field(min_length=1, max_length=4000)


class VideoDownloadStartPayload(BaseModel):
    url: str = Field(min_length=1, max_length=4000)
    save_dir: str = Field(default="", max_length=1024)
    # The name the person gave the video; empty keeps the name the download came with.
    file_name: str = Field(default="", max_length=400)


class DouyinSessionPayload(BaseModel):
    cookies: list[dict] = Field(default_factory=list, max_length=400)
    user_agent: str = Field(min_length=1, max_length=400)


class ThreadsSessionPayload(BaseModel):
    # "name=value; name=value" of the signed-in Threads profile of the app; anything that is not a cookie is dropped by the backend
    cookies: str = Field(default="", max_length=20000)


def register_video_download_routes(app, context, protected) -> VideoDownloadService:
    """Routes for pasting a video link into the media library."""
    dispatcher = getattr(context, "dispatcher", None)

    def reserve(owner: str):
        if dispatcher is None:
            return None
        try:
            return dispatcher.reserve(owner, "network")
        except JobCapacityError as exc:
            raise VideoDownloadError(str(exc)) from exc

    service = VideoDownloadService(
        directory=default_directory,
        reserve=reserve,
        approve=lambda path: context.media.grant(path),
    )
    app.state.video_download_service = service

    @app.post("/api/media-download/inspect", dependencies=protected)
    async def inspect_video_link(payload: VideoLinkPayload) -> dict:
        try:
            return await asyncio.to_thread(service.inspect, payload.url)
        except VideoDownloadCancelled as exc:
            raise HTTPException(status_code=499, detail=str(exc)) from exc
        except VideoDownloadError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/media-download/jobs", dependencies=protected, status_code=202)
    def start_video_download(payload: VideoDownloadStartPayload) -> dict:
        try:
            return service.start(payload.url, payload.save_dir, payload.file_name)
        except VideoDownloadError as exc:
            if exc.code:
                # A recoverable condition (for example an expired Douyin session): report it like a
                # failed job so the app can fix it and retry, instead of showing a dead end.
                return {"id": "", "status": "failed", "error": str(exc), "error_code": exc.code, "progress": 0.0,
                        "source": "", "url": payload.url, "downloaded_bytes": 0, "total_bytes": 0, "speed": 0.0, "file": None}
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/media-download/jobs/{job_id}", dependencies=protected)
    def get_video_download(job_id: str) -> dict:
        try:
            return service.get(job_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ tải video.") from None

    @app.post("/api/media-download/jobs/{job_id}/cancel", dependencies=protected)
    def cancel_video_download(job_id: str) -> dict:
        try:
            return service.cancel(job_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ tải video.") from None

    @app.get("/api/media-download/folder", dependencies=protected)
    def default_download_folder() -> dict:
        """Where downloads go when the person has not chosen a folder."""
        return {"folder": str(default_directory())}

    @app.get("/api/media-download/douyin/session", dependencies=protected)
    def douyin_session_status() -> dict:
        return {"ready": douyin.SESSIONS.peek() is not None}

    @app.post("/api/media-download/douyin/session", dependencies=protected)
    async def create_douyin_session(payload: DouyinSessionPayload) -> dict:
        """Store a guest identity minted by the desktop app, but only if Douyin accepts it."""
        def accept() -> bool:
            session = douyin.SESSIONS.set(payload.cookies, payload.user_agent)
            if douyin.verify_session(session):
                return True
            douyin.SESSIONS.clear()
            return False

        try:
            ready = await asyncio.to_thread(accept)
        except douyin.DouyinError as exc:
            douyin.SESSIONS.clear()
            return {"ready": False, "message": str(exc)}
        if not ready:
            return {"ready": False, "message": "Douyin chưa chấp nhận phiên này. Có thể cần xác minh."}
        return {"ready": True, "message": ""}

    @app.get("/api/media-download/threads/session", dependencies=protected)
    def threads_session_status() -> dict:
        return {"ready": bool(threads_video.SESSION.peek())}

    @app.post("/api/media-download/threads/session", dependencies=protected)
    def set_threads_session(payload: ThreadsSessionPayload) -> dict:
        """Keep the cookies of the app's signed-in Threads profile (in memory) for the Threads links that follow."""
        return {"ready": threads_video.SESSION.set(payload.cookies)}

    @app.delete("/api/media-download/threads/session", dependencies=protected)
    def clear_threads_session() -> dict:
        threads_video.SESSION.clear()
        return {"ready": False}

    @app.delete("/api/media-download/douyin/session", dependencies=protected)
    def clear_douyin_session() -> dict:
        douyin.SESSIONS.clear()
        return {"ready": False}

    app.router.add_event_handler("shutdown", service.shutdown)
    return service
