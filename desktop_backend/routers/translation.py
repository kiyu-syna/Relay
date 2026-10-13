from fastapi import HTTPException

from desktop_backend.schemas import TranslationConfigPayload, TranslationTestPayload
from services.translation import caption_translation_service as translation

SAMPLE_TEXT = "今天的比赛太精彩了 #游戏 #valorant"


def register_routes(app, protected) -> None:
    @app.get("/api/translation/config", dependencies=protected)
    def translation_config() -> dict:
        return translation.get_public_config()

    @app.put("/api/translation/config", dependencies=protected)
    def save_translation_config(payload: TranslationConfigPayload) -> dict:
        try:
            return translation.save_config(
                provider=payload.provider,
                model=payload.model,
                endpoint=payload.endpoint,
                api_key=payload.api_key,
            )
        except translation.TranslationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/translation/key", dependencies=protected)
    def delete_translation_key() -> dict:
        return translation.clear_key()

    @app.post("/api/translation/test", dependencies=protected)
    def test_translation(payload: TranslationTestPayload) -> dict:
        try:
            result = translation.translate_caption(
                payload.text.strip() or SAMPLE_TEXT, payload.prompt
            )
        except translation.TranslationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "translated": result}
