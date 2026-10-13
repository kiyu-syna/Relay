from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path
from urllib.request import urlopen

import uvicorn


LOGGER = logging.getLogger(__name__)
_LOCK = threading.Lock()
_SERVER: uvicorn.Server | None = None


def _healthy() -> bool:
    try:
        with urlopen("http://127.0.0.1:8000/health", timeout=1) as response:
            return response.status == 200
    except Exception:
        return False


def _telegram_app():
    project_root = Path(__file__).resolve().parents[1]
    payment_server_root = project_root / "payment_server"
    if str(payment_server_root) not in sys.path:
        sys.path.insert(0, str(payment_server_root))

    # Kept as a direct import so PyInstaller includes the local Telegram API.
    from app.main import app

    return app


def start_local_telegram_server(timeout_seconds: float = 12.0) -> bool:
    """Start the Telegram relay bundled in Relay, unless port 8000 is ready."""
    global _SERVER
    if _healthy():
        return True

    with _LOCK:
        if _healthy():
            return True
        if _SERVER is None:
            try:
                _SERVER = uvicorn.Server(
                    uvicorn.Config(
                        _telegram_app(),
                        host="127.0.0.1",
                        port=8000,
                        log_level="warning",
                        access_log=False,
                    )
                )
                threading.Thread(
                    target=_SERVER.run,
                    daemon=True,
                    name="dyna-telegram-server",
                ).start()
            except Exception as exc:
                LOGGER.warning("Không khởi động được Telegram server cục bộ: %s", exc)
                _SERVER = None
                return False

    deadline = time.monotonic() + max(0.0, float(timeout_seconds))
    while time.monotonic() < deadline:
        if _healthy():
            LOGGER.info("Telegram server cục bộ đã sẵn sàng trên 127.0.0.1:8000.")
            return True
        time.sleep(0.25)
    LOGGER.warning("Telegram server cục bộ chưa sẵn sàng sau %.1f giây.", timeout_seconds)
    return False
