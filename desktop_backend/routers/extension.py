from datetime import datetime

from fastapi import HTTPException

from desktop_backend.schemas import (
    AssistantCaptionPayload,
    DouyinSelectionCompletePayload,
    DouyinSelectionCreatePayload,
    ExtensionJobPayload,
    ExtensionSavePayload,
    ExtensionTranslatePayload,
)
from application.publishing.extension_upload_service import ExtensionUploadRequest
from services.assistant.ai_assistant_service import AiAssistantError
from services.translation import caption_translation_service as translation


def register_routes(app, context, extension_protected, *, APP_VERSION: str) -> None:
    @app.get("/api/extension/health", dependencies=extension_protected)
    def extension_health() -> dict:
        return {
            "ok": True,
            "service": "Dyna Extension Bridge",
            "version": APP_VERSION,
            "time": datetime.now().isoformat(timespec="seconds"),
        }

    @app.get("/api/extension/profiles", dependencies=extension_protected)
    def extension_profiles() -> dict:
        return {"profiles": context.extension_uploads.list_profiles()}

    @app.get(
        "/api/extension/selections/active",
        dependencies=extension_protected,
    )
    def extension_active_selection() -> dict:
        return {"session": context.douyin_selections.active(extension=True)}

    @app.post(
        "/api/extension/selections",
        dependencies=extension_protected,
        status_code=201,
    )
    def extension_create_selection(
        payload: DouyinSelectionCreatePayload,
    ) -> dict:
        try:
            session = context.douyin_selections.create(payload.source_url)
            return {"ok": True, "session": session}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post(
        "/api/extension/selections/{session_id}/complete",
        dependencies=extension_protected,
        status_code=202,
    )
    def extension_complete_selection(
        session_id: str,
        payload: DouyinSelectionCompletePayload,
    ) -> dict:
        try:
            session = context.douyin_selections.complete(
                session_id,
                [item.model_dump() for item in payload.items],
            )
            return {"ok": True, "session": session}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.post("/api/extension/basket", dependencies=extension_protected, status_code=201)
    def extension_send_basket(payload: DouyinSelectionCompletePayload) -> dict:
        try:
            session = context.douyin_selections.submit_basket(
                [item.model_dump() for item in payload.items]
            )
            return {"ok": True, "session": session}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.post("/api/extension/saved", dependencies=extension_protected, status_code=201)
    def extension_save_video(payload: ExtensionSavePayload) -> dict:
        """The Relay button on a Douyin video: keep it on the Saved tab, and with Shift translate it."""
        try:
            video_id = context.discovery.keep_from_browser(payload.model_dump(exclude={"translate"}))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if payload.translate:
            # Read by the desktop shell, which brings the window forward (see src-tauri/src/lib.rs).
            print(f"DYNA_SHOW_EDIT {video_id}", flush=True)
        return {"ok": True, "video_id": video_id}

    @app.post(
        "/api/extension/jobs",
        dependencies=extension_protected,
        status_code=202,
    )
    def extension_submit_job(payload: ExtensionJobPayload) -> dict:
        try:
            data = payload.model_dump()
            caption = str(data.pop("caption") or "").strip()
            data["platforms"] = tuple(data["platforms"])
            if caption:
                data["description"] = caption
                data["use_supplied_caption"] = True
            return context.extension_uploads.submit(ExtensionUploadRequest(**data))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.get(
        "/api/extension/jobs/{profile_id}/{video_id}",
        dependencies=extension_protected,
    )
    def extension_job_status(profile_id: str, video_id: str) -> dict:
        job = context.extension_uploads.get_job(profile_id, video_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy video trong hàng đợi Relay.")
        return {"job": job}

    @app.post("/api/extension/captions/translate", dependencies=extension_protected)
    def extension_translate_caption(payload: ExtensionTranslatePayload) -> dict:
        """Translate a video's own description with the AI API saved in Settings."""
        try:
            return {"translated": translation.translate_to(payload.text, payload.language)}
        except translation.NotConfiguredError as exc:
            raise HTTPException(
                status_code=412,
                detail="Chưa có API AI. Mở Relay → Cài đặt → API AI, chọn DeepSeek và dán API key.",
            ) from exc
        except translation.TranslationError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/extension/captions/generate", dependencies=extension_protected)
    def extension_generate_caption(payload: AssistantCaptionPayload) -> dict:
        try:
            return context.assistant.generate_caption(
                original_description=payload.original_description,
                instruction=payload.instruction,
                video_label=payload.video_label,
            )
        except AiAssistantError as exc:
            headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
            raise HTTPException(
                status_code=exc.status_code, detail=str(exc), headers=headers
            ) from exc
