"""Small SQLite-backed document store used by the local Telegram relay.

It implements only the subset of the Motor API that the Telegram services use
(equality, ``$gt``/``$gte``/``$lt``/``$lte``/``$in``/``$or`` filters, ``$set``
updates, upsert and ``find_one_and_update``), so Relay needs no MongoDB install.
Collections hold a handful of rows, so filtering is done in Python.
"""

import json
import logging
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

logger = logging.getLogger(__name__)


class ReturnDocument:
    BEFORE = False
    AFTER = True


_DATETIME_TAG = "__datetime__"


def _encode(value: Any) -> Any:
    if isinstance(value, datetime):
        return {_DATETIME_TAG: value.isoformat()}
    if isinstance(value, dict):
        return {key: _encode(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_encode(item) for item in value]
    return value


def _decode(value: Any) -> Any:
    if isinstance(value, dict):
        if set(value) == {_DATETIME_TAG}:
            return datetime.fromisoformat(value[_DATETIME_TAG])
        return {key: _decode(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_decode(item) for item in value]
    return value


def _compare(actual: Any, operator: str, expected: Any) -> bool:
    if operator == "$in":
        return actual in expected
    if operator == "$ne":
        return actual != expected
    if actual is None:
        return False
    try:
        if operator == "$gt":
            return actual > expected
        if operator == "$gte":
            return actual >= expected
        if operator == "$lt":
            return actual < expected
        if operator == "$lte":
            return actual <= expected
    except TypeError:
        return False
    raise ValueError(f"Unsupported query operator: {operator}")


def _matches(document: dict[str, Any], query: dict[str, Any]) -> bool:
    for key, condition in query.items():
        if key == "$or":
            if not any(_matches(document, branch) for branch in condition):
                return False
            continue
        actual = document.get(key)
        if isinstance(condition, dict) and any(str(name).startswith("$") for name in condition):
            if not all(_compare(actual, name, expected) for name, expected in condition.items()):
                return False
        elif actual != condition:
            return False
    return True


class _Collection:
    def __init__(self, store: "LocalStore", name: str) -> None:
        self._store = store
        self._name = name

    def _rows(self) -> list[dict[str, Any]]:
        cursor = self._store.connection.execute(
            f'SELECT id, doc FROM "{self._name}" ORDER BY rowid'
        )
        rows = []
        for row_id, raw in cursor.fetchall():
            document = _decode(json.loads(raw))
            document["_id"] = row_id
            rows.append(document)
        return rows

    def _write(self, document: dict[str, Any]) -> None:
        body = {key: value for key, value in document.items() if key != "_id"}
        self._store.connection.execute(
            f'INSERT OR REPLACE INTO "{self._name}" (id, doc) VALUES (?, ?)',
            (document["_id"], json.dumps(_encode(body), ensure_ascii=False)),
        )
        self._store.connection.commit()

    def _find(self, query: dict[str, Any], sort: list[tuple[str, int]] | None = None):
        found = [row for row in self._rows() if _matches(row, query)]
        for field, direction in reversed(sort or []):
            found.sort(
                key=lambda row: (row.get(field) is None, row.get(field)),
                reverse=direction < 0,
            )
        return found

    @staticmethod
    def _apply(document: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
        updated = dict(document)
        updated.update(update.get("$set", {}))
        return updated

    async def find_one(self, query: dict[str, Any] | None = None, sort=None):
        with self._store.lock:
            found = self._find(query or {}, sort)
            return found[0] if found else None

    async def insert_one(self, document: dict[str, Any]):
        with self._store.lock:
            stored = dict(document)
            stored.setdefault("_id", uuid.uuid4().hex)
            for index in self._store.unique_indexes.get(self._name, []):
                probe = {field: stored.get(field) for field in index}
                if any(_matches(row, probe) for row in self._rows()):
                    raise ValueError(f"Duplicate key in {self._name}: {index}")
            self._write(stored)
            document["_id"] = stored["_id"]
            return SimpleNamespace(inserted_id=stored["_id"])

    async def update_one(self, query: dict[str, Any], update: dict[str, Any], upsert: bool = False):
        with self._store.lock:
            found = self._find(query)
            if found:
                target = found[0]
                updated = self._apply(target, update)
                changed = updated != target
                if changed:
                    self._write(updated)
                return SimpleNamespace(matched_count=1, modified_count=int(changed), upserted_id=None)
            if not upsert:
                return SimpleNamespace(matched_count=0, modified_count=0, upserted_id=None)
            base = {
                key: value
                for key, value in query.items()
                if not key.startswith("$") and not isinstance(value, dict)
            }
            created = self._apply({"_id": uuid.uuid4().hex, **base}, update)
            self._write(created)
            return SimpleNamespace(matched_count=0, modified_count=0, upserted_id=created["_id"])

    async def find_one_and_update(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        sort=None,
        return_document: bool = ReturnDocument.BEFORE,
    ):
        with self._store.lock:
            found = self._find(query, sort)
            if not found:
                return None
            before = found[0]
            after = self._apply(before, update)
            self._write(after)
            return after if return_document else before

    async def delete_one(self, query: dict[str, Any]):
        with self._store.lock:
            found = self._find(query)
            if not found:
                return SimpleNamespace(deleted_count=0)
            self._store.connection.execute(
                f'DELETE FROM "{self._name}" WHERE id = ?', (found[0]["_id"],)
            )
            self._store.connection.commit()
            return SimpleNamespace(deleted_count=1)

    async def delete_many(self, query: dict[str, Any]):
        with self._store.lock:
            found = self._find(query)
            for row in found:
                self._store.connection.execute(
                    f'DELETE FROM "{self._name}" WHERE id = ?', (row["_id"],)
                )
            self._store.connection.commit()
            return SimpleNamespace(deleted_count=len(found))


COLLECTIONS = (
    "telegram_links",
    "telegram_link_codes",
    "telegram_caption_requests",
    "telegram_remote_actions",
)
# Collections whose documents must stay unique on these field sets.
UNIQUE_INDEXES = {
    "telegram_links": [("username",), ("chat_id",)],
    "telegram_link_codes": [("code",)],
    "telegram_caption_requests": [("request_id",)],
    "telegram_remote_actions": [("request_id",)],
}
# Documents carrying an ``expires_at`` older than this are purged on startup,
# replacing MongoDB's TTL indexes.
EXPIRING = ("telegram_link_codes", "telegram_remote_actions")


class LocalStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.lock = threading.RLock()
        self.unique_indexes = UNIQUE_INDEXES
        self.connection = sqlite3.connect(str(path), check_same_thread=False)
        for name in COLLECTIONS:
            self.connection.execute(
                f'CREATE TABLE IF NOT EXISTS "{name}" (id TEXT PRIMARY KEY, doc TEXT NOT NULL)'
            )
        self.connection.commit()
        self._purge_expired()

    def _purge_expired(self) -> None:
        now = datetime.now(timezone.utc)
        for name in EXPIRING:
            collection = _Collection(self, name)
            for row in collection._rows():
                expires_at = row.get("expires_at")
                if isinstance(expires_at, datetime) and expires_at <= now:
                    self.connection.execute(f'DELETE FROM "{name}" WHERE id = ?', (row["_id"],))
        self.connection.commit()

    def __getattr__(self, name: str) -> _Collection:
        if name.startswith("_") or name not in COLLECTIONS:
            raise AttributeError(name)
        return _Collection(self, name)

    def close(self) -> None:
        with self.lock:
            self.connection.close()


_store: LocalStore | None = None


def database_path() -> Path:
    data_root = str(os.environ.get("DYNA_DATA_DIR") or "").strip()
    if data_root:
        return Path(data_root) / "payment_server" / "telegram.sqlite3"
    return Path(__file__).resolve().parents[2] / "telegram.sqlite3"


async def connect_db() -> LocalStore:
    global _store
    if _store is None:
        _store = LocalStore(database_path())
        logger.info("Telegram store ready: %s", _store.path)
    return _store


async def disconnect_db() -> None:
    global _store
    if _store is not None:
        _store.close()
        _store = None


def get_db() -> LocalStore:
    if _store is None:
        raise RuntimeError("Telegram store is not connected")
    return _store
