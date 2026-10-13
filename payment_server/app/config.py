import os
import sys
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVER_URL: str = "http://localhost:8000"
    CORS_ORIGINS: str = ""
    DEBUG: bool = False
    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_BOT_USERNAME: str = ""
    TELEGRAM_POLLING_ENABLED: bool = True

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    configured = str(os.environ.get("DYNA_TELEGRAM_ENV_FILE") or "").strip()
    if configured:
        env_file = Path(configured)
    else:
        candidates = []
        data_root = str(os.environ.get("DYNA_DATA_DIR") or "").strip()
        if data_root:
            candidates.append(Path(data_root) / "payment_server" / ".env")
        bundle_root = getattr(sys, "_MEIPASS", None)
        if bundle_root:
            # Packaged build: build-backend.ps1 ships a Telegram-only .env here.
            candidates.append(Path(bundle_root) / "payment_server" / ".env")
        candidates.append(Path(__file__).resolve().parents[1] / ".env")
        env_file = next((path for path in candidates if path.is_file()), candidates[-1])
    return Settings(_env_file=str(env_file))
