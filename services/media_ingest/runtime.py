from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger("relay.media_ingest")


def runtime_dir() -> Path:
    """Where downloads and phone uploads are kept (RELAY_MEDIA_DIR overrides)."""
    configured = os.getenv("RELAY_MEDIA_DIR", "").strip()
    if configured:
        path = Path(configured).expanduser().resolve()
    else:
        local_app_data = os.getenv("LOCALAPPDATA", "").strip()
        base = Path(local_app_data) if local_app_data else Path.home()
        path = base / "Dyna" / "relay-media"
    path.mkdir(parents=True, exist_ok=True)
    return path
