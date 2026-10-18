"""Who is processing videos for Relay right now, and with which presets.

An outside processor (DynaCut) reports in every few seconds. Relay only needs to know
whether one is there and what it can offer, so the report is kept in one small file.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from core.runtime_paths import profile_state_dir

ONLINE_WITHIN_SECONDS = 45
MAX_PRESETS = 100
_LOCK = threading.RLock()


def _registry_path() -> Path:
    return profile_state_dir() / "processing_processor.json"


def _clean_presets(raw: Any) -> list[dict[str, str]]:
    presets: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        preset_id = str(entry.get("id") or "").strip()[:80]
        name = str(entry.get("name") or "").strip()[:80]
        if not preset_id or not name or preset_id in seen:
            continue
        seen.add(preset_id)
        presets.append({"id": preset_id, "name": name})
        if len(presets) >= MAX_PRESETS:
            break
    return presets


def _read() -> dict[str, Any]:
    try:
        data = json.loads(_registry_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def report(processor_id: str, name: str, presets: Any) -> None:
    """Record a heartbeat from a processor."""
    record = {
        "processor_id": str(processor_id or "")[:80],
        "name": str(name or "")[:80],
        "presets": _clean_presets(presets),
        "last_seen": time.time(),
    }
    path = _registry_path()
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, path)


def status(now: float | None = None) -> dict[str, Any]:
    """`online` is true while the last heartbeat is recent; the presets stay known when it is not."""
    with _LOCK:
        record = _read()
    last_seen = float(record.get("last_seen") or 0)
    current = time.time() if now is None else now
    return {
        "online": bool(last_seen) and current - last_seen <= ONLINE_WITHIN_SECONDS,
        "processor_id": str(record.get("processor_id") or ""),
        "name": str(record.get("name") or ""),
        "presets": _clean_presets(record.get("presets")),
        "last_seen": last_seen,
    }
