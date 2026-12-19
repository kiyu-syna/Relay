"""Routes for adding videos to the publish list from a link or from a phone (ported from Dyna Sub)."""
import base64
import uuid
from pathlib import Path
from types import SimpleNamespace

from fastapi import HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from application.publishing.cover_validation import COVER_EXTENSIONS, COVER_MAX_BYTES, validate_cover_image
from services.media_ingest.dropped_upload import MAX_DROPPED_BYTES, DroppedUploadError, store_dropped_video
from services.media_ingest.job_dispatcher import JobDispatcher
from services.media_ingest.mobile_upload import register_mobile_upload_routes
from services.media_ingest.runtime import runtime_dir
from services.media_ingest.video_download_router import register_video_download_routes
from services.publishing.video_thumbnail import thumbnail_for

_VIDEO_SUFFIXES = {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi"}


class ThumbnailPayload(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


def register_routes(app, context, protected, media_protected=None) -> None:
    media_protected = media_protected if media_protected is not None else protected
    # Dyna Sub hands these routes its project context; Relay has no project media registry, so files are used by path.
    ingest_context = SimpleNamespace(dispatcher=JobDispatcher(), media=SimpleNamespace(grant=lambda _path: None))
    register_mobile_upload_routes(app, protected)
    register_video_download_routes(app, ingest_context, protected)

    @app.post("/api/local-media/thumbnail", dependencies=protected)
    def local_video_thumbnail(payload: ThumbnailPayload) -> dict:
        """A cover frame of a video picked for the publish list, as a data URL."""
        source = Path(payload.path)
        if source.suffix.lower() not in _VIDEO_SUFFIXES or not source.is_absolute() or not source.is_file():
            raise HTTPException(status_code=404, detail="Không tìm thấy video.")
        thumbnail = thumbnail_for(source, runtime_dir() / "thumbnails")
        if thumbnail is None:
            raise HTTPException(status_code=404, detail="Không tạo được ảnh bìa cho video này.")
        encoded = base64.b64encode(thumbnail.read_bytes()).decode("ascii")
        return {"data_url": f"data:image/jpeg;base64,{encoded}"}

    @app.post("/api/local-media/upload", dependencies=media_protected)
    async def upload_dropped_video(request: Request, name: str = Query(min_length=1, max_length=400)) -> dict:
        """A video dragged onto the publish list. The page sends the file itself as the body and gets its new path back."""
        if int(request.headers.get("content-length") or 0) > MAX_DROPPED_BYTES:
            raise HTTPException(status_code=413, detail="Video quá lớn.")
        try:
            return await store_dropped_video(request.stream(), name, runtime_dir() / "media" / "dropped")
        except DroppedUploadError as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error

    @app.post("/api/local-media/upload-cover", dependencies=media_protected)
    async def upload_cover(request: Request, name: str = Query(min_length=1, max_length=400)) -> dict:
        """A cover image dropped on the publish form; kept in the app's folder so jobs can reach it later."""
        suffix = Path(name.replace("\\", "/").rsplit("/", 1)[-1]).suffix.lower()
        if suffix not in COVER_EXTENSIONS:
            raise HTTPException(status_code=415, detail="Ảnh cover phải là .jpg, .png hoặc .webp.")
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > COVER_MAX_BYTES:
                raise HTTPException(status_code=413, detail="Ảnh cover quá lớn (tối đa 20 MB).")
        folder = runtime_dir() / "media" / "covers"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{uuid.uuid4().hex}{suffix}"
        target.write_bytes(body)
        try:
            validate_cover_image(str(target))
        except ValueError as error:
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {"path": str(target), "name": Path(name).name, "bytes": len(body)}

    @app.get("/api/local-media/image", dependencies=media_protected)
    def local_image(path: str):
        """A cover image picked for a video, for the preview in the publish form."""
        source = Path(path)
        types = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
        media_type = types.get(source.suffix.lower())
        if media_type is None or not source.is_absolute() or not source.is_file():
            raise HTTPException(status_code=404, detail="Không tìm thấy ảnh.")
        return FileResponse(source, media_type=media_type)

    @app.get("/api/local-media/video", dependencies=media_protected)
    def local_video(path: str):
        """The video file itself, for the preview player (a <video> element cannot send headers, so this takes the media token)."""
        source = Path(path)
        if source.suffix.lower() not in _VIDEO_SUFFIXES or not source.is_absolute() or not source.is_file():
            raise HTTPException(status_code=404, detail="Không tìm thấy video.")
        media_type = {".webm": "video/webm", ".mkv": "video/x-matroska", ".mov": "video/quicktime"}.get(source.suffix.lower(), "video/mp4")
        return FileResponse(source, media_type=media_type)
