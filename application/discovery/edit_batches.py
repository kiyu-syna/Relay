"""Videos picked on the Discovery page that DynaCut edits.

One settings panel is prepared ahead and kept waiting, so asking for an edit only has to show it
and say which videos it is for. Nothing is downloaded until
the person presses Start there: Relay then downloads the picked videos, DynaCut runs them and
reports back how far each one is and where the finished file went. Nothing here publishes.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from application.publishing.douyin_selection_service import DouyinSelectionService
from core.runtime_paths import profile_state_dir, runtime_root
from core.utils import logger

MAX_BATCH_VIDEOS = 50
KEPT_BATCHES = 20
# DynaCut reports every few seconds while it works; this long without a word means it is gone.
SILENT_AFTER_SECONDS = 90
# A waiting settings panel says so every 5 seconds; after this long it is opened again.
PANEL_SILENT_SECONDS = 15
FINAL_VIDEO_STATES = {"done", "failed", "cancelled"}


def _open_dynacut(url: str) -> None:
    from urllib.parse import parse_qs, urlsplit
    from services.integrations.dynacut_runtime import runtime
    runtime.open_batch(parse_qs(urlsplit(url).query)["id"][0])


def _percent(value: Any) -> int:
    try:
        return int(min(100, max(0, float(value))))
    except (TypeError, ValueError):
        return 0


class EditBatchService:
    def __init__(
        self,
        discovery,
        *,
        root: Path | None = None,
        state_file: Path | None = None,
        download: Callable[..., Path] = DouyinSelectionService._download_direct,
        launcher: Callable[[str], None] = _open_dynacut,
        clock: Callable[[], float] = time.time,
        background: bool = True,
    ):
        self.discovery = discovery
        self.root = Path(root or runtime_root() / "processing" / "discovery")
        self.state_file = Path(state_file or profile_state_dir() / "edit_batches.json")
        self.download = download
        self.launcher = launcher
        self.clock = clock
        self.background = background
        self._lock = threading.RLock()
        self.batches: list[dict[str, Any]] = self._load()

    # -- storage -------------------------------------------------------------

    def _load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        batches = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
        # Settings that were never started are forgotten.
        batches = [item for item in batches if item.get("status") != "setup" or item.get("started")]
        # A download that was running when Relay closed is not running any more.
        for batch in batches:
            # Embedded pages belong to a live host, never to a restored process.
            batch["runner_url"] = ""
            batch["panel_url"] = ""
            if batch.get("status") != "downloading":
                continue
            batch["status"] = "cancelled"
            for video in batch.get("videos", []):
                if video.get("state") == "downloading":
                    video.update(state="failed", message="Relay đã tắt khi đang tải. Hãy chọn lại video này.")
        return batches

    def _save_locked(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.batches, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, self.state_file)

    def _find_locked(self, batch_id: str) -> dict[str, Any]:
        for batch in self.batches:
            if batch["id"] == batch_id:
                return batch
        raise LookupError("Không tìm thấy lượt edit này.")

    # -- what the page shows -------------------------------------------------

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            now = self.clock()
            shown = []
            for batch in self.batches:
                copy = json.loads(json.dumps(batch))
                copy.pop("items", None)
                if copy["status"] == "setup" and now - float(copy.get("seen_at") or 0) > PANEL_SILENT_SECONDS:
                    copy["panel_url"] = ""
                    copy["runner_url"] = ""
                if copy["status"] == "running" and now - float(copy.get("seen_at") or 0) > SILENT_AFTER_SECONDS:
                    copy["status"] = "interrupted"
                shown.append(copy)
            return shown

    # -- the person's actions ------------------------------------------------

    def create(self, video_ids: list[str]) -> dict[str, Any]:
        """Give the waiting settings panel these videos, opening one if there is none. No videos: only prepare it."""
        # Preparing ahead is only for someone who has asked for an edit before.
        if not video_ids and not self.state_file.exists():
            return {"id": ""}
        items = self.discovery.items_for(video_ids, MAX_BATCH_VIDEOS) if video_ids else []
        with self._lock:
            now = self.clock()
            batch = next(
                (item for item in self.batches if item["status"] == "setup" and not item.get("started")), None
            )
            if batch is None:
                batch_id = uuid.uuid4().hex
                batch = {
                    "id": batch_id,
                    "created_at": now,
                    "status": "setup",
                    # Start has been pressed at least once.
                    "started": False,
                    "items": [],
                    "message": "",
                    "seen_at": 0,
                    # Where DynaCut serves the settings panel of this batch, shown inside Relay.
                    "panel_url": "",
                    "output_dir": str(self.root / batch_id / "output"),
                    "videos": [],
                }
                self.batches.insert(0, batch)
                self._trim_locked()
                alive = False
            else:
                alive = now - float(batch.get("seen_at") or 0) <= PANEL_SILENT_SECONDS
            if video_ids or not batch["videos"]:
                # What is needed to download later, even after a new scan replaced the list.
                batch["items"] = items
                batch["videos"] = [
                    {
                        "video_id": item["video_id"],
                        "title": str(item.get("description") or item["video_id"])[:200],
                        "author": str(item.get("author_nickname") or "")[:80],
                        "cover_url": str(item.get("thumbnail_url") or ""),
                        "info": item.get("info"),
                        "state": "waiting",
                        "progress": 0,
                        "message": "",
                        "input_path": "",
                        "output_path": "",
                    }
                    for item in items
                ]
            batch["message"] = ""
            if not alive:
                batch["panel_url"] = ""
            self._save_locked()
            batch_id = batch["id"]
        if not alive:
            self._launch(batch_id)
        return {"id": batch_id}

    def start(self, batch_id: str) -> None:
        """Start was pressed in the settings panel: fetch what is not here yet."""
        with self._lock:
            batch = self._find_locked(batch_id)
            if batch["status"] != "setup":
                raise RuntimeError("Lượt edit này đã bắt đầu.")
            if not batch["videos"]:
                raise RuntimeError("Chưa chọn video nào để edit.")
            missing = []
            for video in batch["videos"]:
                if video["state"] == "done":
                    continue
                here = os.path.isfile(video["input_path"])
                video.update(state="waiting" if here else "downloading", progress=0, message="")
                if not here:
                    missing.append(video["video_id"])
            items = [item for item in batch.get("items", []) if item["video_id"] in missing]
            batch.update(status="downloading", started=True, message="", panel_url="")
            self._save_locked()
        if self.background:
            threading.Thread(
                target=self._download_all, args=(batch_id, items), daemon=True, name="edit-download"
            ).start()
        else:
            self._download_all(batch_id, items)

    def open(self, batch_id: str) -> None:
        """Show the settings again: for a stopped run or failed videos."""
        with self._lock:
            batch = self._find_locked(batch_id)
            if batch["status"] == "downloading":
                raise RuntimeError("Video đang được tải, đợi một chút.")
            pending = [video for video in batch["videos"] if video["state"] != "done"]
            if not pending:
                raise RuntimeError("Không còn video nào để edit.")
            for video in pending:
                video.update(state="waiting", progress=0, message="")
            batch.update(status="setup", message="", panel_url="")
            self._save_locked()
        self._launch(batch_id)

    def remove(self, batch_id: str) -> None:
        """Take a batch off the list. A running one stops at DynaCut's next report. Finished files stay."""
        with self._lock:
            batch = self._find_locked(batch_id)
            self.batches.remove(batch)
            self._save_locked()
        self._delete_downloads(batch)

    def remove_video(self, batch_id: str, video_id: str) -> None:
        """Take one finished or stopped video off the list; the batch goes with its last one."""
        with self._lock:
            batch = self._find_locked(batch_id)
            if batch["status"] in {"downloading", "running", "paused"}:
                raise RuntimeError("Lượt edit này đang chạy.")
            batch["videos"] = [video for video in batch["videos"] if video["video_id"] != video_id]
            if batch["videos"]:
                self._save_locked()
                return
        self.remove(batch_id)

    # -- DynaCut -------------------------------------------------------------

    def handoff(self, batch_id: str) -> dict[str, Any]:
        with self._lock:
            batch = self._find_locked(batch_id)
            videos = [
                {"video_id": video["video_id"], "title": video["title"], "input_path": video["input_path"]}
                for video in batch["videos"]
                if video["state"] != "done" and os.path.isfile(video["input_path"])
            ]
            output_dir = batch["output_dir"]
            status = batch["status"]
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        return {"id": batch_id, "status": status, "output_dir": output_dir, "videos": videos}

    def report(
        self, batch_id: str, status: str, videos: list[dict[str, Any]], message: str = "", panel_url: str | None = None, runner_url: str | None = None
    ) -> None:
        with self._lock:
            batch = self._find_locked(batch_id)
            folder = Path(batch["output_dir"]).resolve()
            known = {video["video_id"]: video for video in batch["videos"]}
            for update in videos:
                video = known.get(str(update.get("video_id") or ""))
                if video is None:
                    continue
                state = str(update.get("state") or "")
                if state not in {"waiting", "running", *FINAL_VIDEO_STATES}:
                    continue
                video.update(state=state, progress=_percent(update.get("progress")))
                video["message"] = str(update.get("message") or "")[:300]
                if state != "done":
                    continue
                output = Path(str(update.get("output_path") or "")).resolve()
                if output.is_relative_to(folder) and output.is_file():
                    video.update(output_path=str(output), progress=100)
                else:
                    video.update(state="failed", message="Không thấy tệp kết quả.")
            # A late "still waiting" from the settings panel never undoes a Start.
            if status == "setup" and batch["status"] != "setup":
                return
            if status in {"running", "paused", "done", "cancelled", "setup"}:
                batch["status"] = status
            batch["message"] = str(message or "")[:300]
            # Only a page on this computer is ever shown inside Relay.
            if panel_url is not None:
                from urllib.parse import urlsplit
                parsed = urlsplit(panel_url)
                batch["panel_url"] = panel_url if parsed.scheme == "http" and parsed.hostname == "127.0.0.1" else ""
            if batch["status"] != "setup":
                batch["panel_url"] = ""
            if runner_url is not None:
                from urllib.parse import urlsplit
                parsed = urlsplit(runner_url)
                batch["runner_url"] = runner_url if parsed.scheme == "http" and parsed.hostname == "127.0.0.1" else ""
            if batch["status"] in {"done", "cancelled"}:
                batch["runner_url"] = ""
            batch["seen_at"] = self.clock()
            self._save_locked()

    # -- inside --------------------------------------------------------------

    def _download_all(self, batch_id: str, items: list[dict[str, Any]]) -> None:
        for item in items:
            video_id = item["video_id"]
            if not self._set_video(batch_id, video_id):
                return  # removed while downloading
            destination = self.root / batch_id / "input" / f"{video_id}.mp4"
            try:
                kept = str(item.get("local_path") or "")
                if kept and os.path.isfile(kept):
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(kept, destination)
                    self._set_video(batch_id, video_id, state="waiting", progress=0, input_path=str(destination))
                    continue
                path = self.download(
                    item,
                    destination,
                    on_progress=lambda value, video_id=video_id: self._set_video(
                        batch_id, video_id, save=False, progress=_percent(value)
                    ),
                )
                self._set_video(batch_id, video_id, state="waiting", progress=0, input_path=str(path))
            except Exception as exc:
                logger.warning("[Edit tự động] Không tải được video %s: %s", video_id, exc)
                self._set_video(batch_id, video_id, state="failed", progress=0, message="Không tải được video.")
        with self._lock:
            try:
                batch = self._find_locked(batch_id)
            except LookupError:
                return
            ready = any(video["state"] == "waiting" for video in batch["videos"])
            batch["status"] = "running" if ready else "done"
            batch["seen_at"] = self.clock()
            self._save_locked()

    def _set_video(self, batch_id: str, video_id: str, *, save: bool = True, **changes: Any) -> bool:
        with self._lock:
            try:
                batch = self._find_locked(batch_id)
            except LookupError:
                return False
            for video in batch["videos"]:
                if video["video_id"] == video_id:
                    video.update(changes)
            if save:
                self._save_locked()
            return True

    def _launch(self, batch_id: str) -> None:
        try:
            self.launcher(f"dynacut://relay-edit?id={batch_id}")
        except Exception as exc:
            logger.warning("[Edit tự động] Không mở được DynaCut: %s", exc)
            with self._lock:
                self._find_locked(batch_id)["message"] = "Không gọi được DynaCut. Hãy kiểm tra DynaCut đã được cài, rồi bấm Mở cài đặt."
                self._save_locked()

    def _trim_locked(self) -> None:
        while len(self.batches) > KEPT_BATCHES:
            self._delete_downloads(self.batches.pop())

    def _delete_downloads(self, batch: dict[str, Any]) -> None:
        shutil.rmtree(self.root / batch["id"] / "input", ignore_errors=True)
