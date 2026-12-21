"""Rules, tasks and settings of the comment feature, in one JSON file under ``runtime/state/comments``.

Writes go to a temporary file that replaces the real one, so a crash never leaves half a file. When the file
cannot be read (damaged by hand), it is kept aside as ``comments.broken-<time>.json`` and a fresh one starts.
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from core.runtime_paths import state_dir
from core.utils import logger

TERMINAL = {"done", "failed", "canceled"}
KEEP_TERMINAL_DAYS = 30
MAX_TERMINAL_TASKS = 3000


def _replace_with_retry(source: Path, target: Path, attempts: int = 8) -> None:
    delay = 0.05
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:  # an antivirus scan or the indexer holds the file for a moment
            if attempt == attempts - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.5)


def _empty() -> dict[str, Any]:
    return {
        "version": 1,
        "rules": {},
        "tasks": {},
        "settings": {},
        "blocks": {},
        "accounts": {},
        "risk": {},  # per account: how many CAPTCHAs in a row, and calm runs since
        "pace": {},  # per account: browser work in the current stretch, and the rest it earned
        "seen": {},  # per account: each post's comment count when it was last read
        "network": [],  # recent CAPTCHAs: which account, on which network
    }


class CommentStore:
    def __init__(self, path: str | os.PathLike | None = None):
        self.path = Path(path) if path else state_dir() / "comments" / "comments.json"
        self._lock = threading.RLock()
        self._data: dict[str, Any] | None = None

    # -- file -----------------------------------------------------------------------------------------------
    def _load(self) -> dict[str, Any]:
        if self._data is not None:
            return self._data
        data = _empty()
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("not an object")
                for key, default in _empty().items():
                    value = loaded.get(key, default)
                    data[key] = value if isinstance(value, type(default)) else default
            except (OSError, ValueError) as exc:
                broken = self.path.with_name(f"comments.broken-{int(time.time())}.json")
                try:
                    os.replace(self.path, broken)
                except OSError:
                    pass
                logger.error("[Bình luận] Tệp dữ liệu bình luận hỏng (%s); đã cất sang %s và tạo tệp mới.", exc, broken.name)
        self._data = data
        return data

    def _save(self) -> None:
        data = self._load()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(temporary, self.path)

    # -- access ---------------------------------------------------------------------------------------------
    def read(self, reader: Callable[[dict[str, Any]], Any]) -> Any:
        """``reader`` sees a private copy; changing it changes nothing."""
        with self._lock:
            return copy.deepcopy(reader(self._load()))

    def update(self, writer: Callable[[dict[str, Any]], Any]) -> Any:
        """``writer`` changes the data in place; it is saved when ``writer`` returns, and dropped if it raises."""
        with self._lock:
            data = self._load()
            backup = copy.deepcopy(data)
            try:
                result = writer(data)
                self._prune(data)
                self._save()
            except BaseException:
                self._data = backup
                raise
            return copy.deepcopy(result)

    @staticmethod
    def _prune(data: dict[str, Any], now: datetime | None = None) -> None:
        tasks = data.get("tasks") or {}
        cutoff = ((now or datetime.now()) - timedelta(days=KEEP_TERMINAL_DAYS)).isoformat(timespec="seconds")
        finished = sorted(
            (task.get("updated_at") or "", task_id)
            for task_id, task in tasks.items()
            if task.get("status") in TERMINAL
        )
        drop = {task_id for stamp, task_id in finished if stamp < cutoff}
        overflow = len(finished) - len(drop) - MAX_TERMINAL_TASKS
        if overflow > 0:
            drop.update(task_id for _stamp, task_id in [item for item in finished if item[1] not in drop][:overflow])
        for task_id in drop:
            tasks.pop(task_id, None)
