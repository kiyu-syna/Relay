from fastapi import HTTPException

from desktop_backend.schemas import AssistantCaptionPayload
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

