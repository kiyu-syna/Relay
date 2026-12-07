from fastapi import HTTPException

from desktop_backend.schemas import AssistantCaptionPayload, CaptionPromptTestPayload
from services.assistant.ai_assistant_service import AiAssistantError


def register_routes(app, context, protected) -> None:
    @app.post("/api/assistant/captions/generate", dependencies=protected)
    def assistant_generate_caption(payload: AssistantCaptionPayload) -> dict:
        try:
            return context.assistant.generate_caption(
                original_description=payload.original_description,
                instruction=payload.instruction,
                video_label=payload.video_label,
            )
        except AiAssistantError as exc:
            headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
            raise HTTPException(
                status_code=exc.status_code,
                detail=str(exc),
                headers=headers,
            ) from exc

    @app.post("/api/assistant/captions/test-prompt", dependencies=protected)
    def assistant_test_caption_prompt(payload: CaptionPromptTestPayload) -> dict:
        """Run a profile's caption prompt exactly as publishing would, so its output can be previewed."""
        from profile_automation.pipeline.downloads.captions import generate_caption_from_prompt

        if not payload.prompt.strip():
            raise HTTPException(status_code=400, detail="Chưa nhập prompt.")
        try:
            caption = generate_caption_from_prompt(payload.prompt)
        except Exception as exc:  # NotConfiguredError, TranslationError, network errors
            raise HTTPException(status_code=502, detail=str(exc) or exc.__class__.__name__) from exc
        if not caption:
            raise HTTPException(status_code=502, detail="AI không trả về nội dung.")
        return {"caption": caption}

