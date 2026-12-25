"""Search Douyin by topic in the background and keep the latest results for the desktop app.

A scan opens, for each keyword, the page Douyin's search box leads to, with the chosen
Douyin filters in its address, and keeps Douyin's own order. Each scan replaces the list:
what is shown is what that scan found.
"""

from __future__ import annotations

import json
import os
import threading
import time
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

from application.discovery.collector import BrowserCollector
from application.discovery.ranking import Candidate, hourly_rate, load_used_ids
from application.publishing.douyin_selection_service import DouyinSelectionService
from core.account_alerts import report_account_issue
from core.runtime_paths import profile_state_dir, state_dir
from core.utils import logger
from services.publishing.video_validation_service import validate_video_file


MAX_KEYWORDS = 10
MAX_SEND = 50
MAX_RESULTS = 4000
# How long a video is remembered, so later scans can leave it out.
SEEN_DAYS = 30
LOGIN_TIMEOUT_SECONDS = 300
VERIFY_TIMEOUT_SECONDS = 300
ACTIONS = ("search", "login")
# How far a page is read; several never run out.
READ_AT_MOST = 140
# The filters Douyin's search offers, put into the address (see collector.search_url).
CHOICES = {
    "tab": ("general", "video"),
    "sort_type": (0, 1, 2),
    "publish_time": (0, 1, 7, 180),
    "duration": (0, 1, 2, 3),
    "scope": (0, 1, 2, 3),
    # Image posts are not offered: only videos can be reposted.
    "content": (0, 1),
}
# Each filter as Douyin's panel names it: the group's title and the choices by value.
PANEL = {
    "sort_type": ("排序依据", {1: "最多点赞", 2: "最新发布"}),
    "publish_time": ("发布时间", {1: "一天内", 7: "一周内", 180: "半年内"}),
    "duration": ("视频时长", {1: "1分钟以下", 2: "1-5分钟", 3: "5分钟以上"}),
    "scope": ("搜索范围", {1: "关注的人", 2: "最近看过", 3: "还未看过"}),
    "content": ("内容形式", {1: "视频"}),
}
# These cannot be put into the address, so choosing one means clicking the panel.
CLICK_ONLY = ("duration", "scope", "content")
DEFAULT_SETTINGS: dict[str, Any] = {
    "profile_id": "",
    "keywords": [],
    "tab": "general",
    "sort_type": 0,
    "publish_time": 0,
    "duration": 0,
    "scope": 0,
    "content": 0,
    "auto_enabled": False,
    # Hours between automatic searches.
    "search_hours": 2,
    # Leave out videos an earlier scan already listed.
    "skip_seen": False,
}
SEARCH_HOURS_LIMITS = (1, 24)
# How many descriptions are sent to the translator at once; the list shows each batch as it is done.
TRANSLATE_BATCH = 16


class DiscoveryStopped(RuntimeError):
    """Douyin refused, or the account cannot be used: automatic runs must not carry on."""


class VerificationNeeded(DiscoveryStopped):
    """Douyin wants a person to confirm they are one, on the search named by ``search``."""

    def __init__(self, message: str, keyword: str, search: tuple[str, int, int]) -> None:
        super().__init__(message)
        self.keyword = keyword
        self.search = search


def filter_plan(settings: dict) -> tuple[int, int, tuple[tuple[str, str], ...]]:
    """What goes into the address as (sort_type, publish_time), and what has to be clicked.

    When anything needs the panel, every chosen filter is clicked there, as by hand.
    """
    if not any(settings[key] for key in CLICK_ONLY):
        return settings["sort_type"], settings["publish_time"], ()
    clicks = tuple((group, names[settings[key]]) for key, (group, names) in PANEL.items() if settings[key])
    return 0, 0, clicks


def clean_settings(current: dict, changes: dict) -> dict:
    settings = {**DEFAULT_SETTINGS, **current}
    for key, value in changes.items():
        if key not in DEFAULT_SETTINGS:
            continue
        if key == "profile_id":
            settings[key] = str(value or "").strip()
        elif key == "keywords":
            words = [" ".join(str(word).split())[:60] for word in value or []]
            settings[key] = list(dict.fromkeys(word for word in words if word))[:MAX_KEYWORDS]
        elif key in {"auto_enabled", "skip_seen"}:
            settings[key] = bool(value)
        elif key in CHOICES:
            if value not in CHOICES[key]:
                raise ValueError("Lựa chọn tìm kiếm không hợp lệ.")
            settings[key] = value
        else:
            low, high = SEARCH_HOURS_LIMITS
            settings[key] = min(max(float(value), low), high)
    return settings


class DiscoveryService:
    def __init__(
        self,
        selections=None,
        *,
        directory: str | Path | None = None,
        collector=None,
        used_ids: Callable[[], set[str]] | None = None,
        now: Callable[[], float] = time.time,
        translator: Callable[[list[str]], dict[str, str]] | None = None,
        downloader: Callable[..., Path] | None = None,
    ) -> None:
        self.selections = selections
        self.downloader = downloader or DouyinSelectionService._download_direct
        # Turns descriptions into Vietnamese; without one the list simply shows them as they are.
        self.translator = translator
        self.directory = Path(directory or state_dir() / "discovery")
        self.collector = collector or BrowserCollector()
        self._used_ids = used_ids or (lambda: load_used_ids(profile_state_dir()))
        self._now = now
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None
        self._scheduler: threading.Thread | None = None
        self._scheduler_stop = threading.Event()
        self._status = {"busy": False, "task": "", "message": "", "error": ""}
        self.settings = clean_settings({}, self._load("settings.json", {}))
        # Rows saved by an older version lack fields the table needs, so they are dropped.
        self.videos: list[dict] = [
            row for row in self._load("videos.json", []) if "rate" in row and "is_new" in row
        ]
        self.seen: dict[str, float] = self._load("seen.json", {})
        # Videos the person keeps, newest first. Their files are downloaded, because the links expire.
        self.saved: list[dict] = self._load("saved.json", [])
        for row in self.saved:
            if row.get("save_state") == "downloading":
                row["save_state"] = "failed"
        if any(self._lacks_facts(row) for row in self.saved):
            threading.Thread(target=self._read_missing_facts, daemon=True, name="discovery-facts").start()
        # Vietnamese text by the original description, so a video seen again is not translated again.
        self.translations: dict[str, str] = {
            str(text): str(done) for text, done in self._load("translations.json", {}).items() if done
        }
        self._translating = False
        self._translate_again = False
        saved = self._load("meta.json", {})
        self.meta: dict = {"last_search_at": saved.get("last_search_at", 0)}
        # After a restart, wait at least a minute before the first automatic search.
        self._next_run_at = max(now() + 60, self.meta["last_search_at"] + self.settings["search_hours"] * 3600)

    # -- files -------------------------------------------------------------

    def _load(self, name: str, fallback):
        try:
            return json.loads((self.directory / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return fallback

    def _save(self, name: str, value) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / name
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, path)

    # -- what the app shows -------------------------------------------------

    def snapshot(self) -> dict:
        used = self._used_ids()
        with self._lock:
            def shown(item: dict) -> dict:
                return {**{k: v for k, v in item.items() if k != "download_urls"},
                        "already_used": item["aweme_id"] in used,
                        "desc_vi": self.translations.get(item.get("desc", ""), "") or item.get("desc_vi", "")}

            videos = [shown(item) for item in self.videos]
            return {
                "settings": deepcopy(self.settings),
                "status": {
                    **self._status,
                    "last_search_at": self.meta["last_search_at"],
                    "next_run_at": round(self._next_run_at) if self.settings["auto_enabled"] else 0,
                },
                "videos": videos,
                "saved": [shown(item) for item in self.saved],
            }

    # -- commands -----------------------------------------------------------

    def update_settings(self, changes: dict) -> dict:
        with self._lock:
            was_auto = self.settings["auto_enabled"]
            settings = clean_settings(self.settings, changes)
            if settings["auto_enabled"] and not settings["profile_id"]:
                raise ValueError("Hãy chọn Profile dùng để quét Douyin.")
            self.settings = settings
            self._save("settings.json", settings)
            if settings["auto_enabled"] and not was_auto:
                self._next_run_at = self._now()
                self._status["error"] = ""
        return deepcopy(settings)

    def run(self, action: str) -> None:
        if action not in ACTIONS:
            raise ValueError("Tác vụ không hợp lệ.")
        with self._lock:
            if not self.settings["profile_id"]:
                raise ValueError("Hãy chọn Profile dùng để quét Douyin.")
            if action == "search" and not self.settings["keywords"]:
                raise ValueError("Hãy thêm ít nhất một từ khóa chủ đề.")
            if self._status["busy"]:
                raise RuntimeError("Đang có một tác vụ khám phá chạy.")
            self._cancel.clear()
            self._status = {"busy": True, "task": action, "message": "Đang mở trình duyệt…", "error": ""}
            self._worker = threading.Thread(
                target=self._work, args=(action,), daemon=True, name=f"douyin-discovery-{action}"
            )
            self._worker.start()

    def stop(self) -> None:
        """Cancel the running task and turn automatic runs off."""
        self._cancel.set()
        self.update_settings({"auto_enabled": False})

    def wait(self, timeout: float | None = None) -> None:
        worker = self._worker
        if worker is not None:
            worker.join(timeout)

    # -- kept videos --------------------------------------------------------

    def _known(self) -> dict[str, dict]:
        """Every video the app knows: the kept ones, replaced by the latest scan's data where listed."""
        found = {item["aweme_id"]: item for item in self.saved}
        for item in self.videos:
            found[item["aweme_id"]] = {**found.get(item["aweme_id"], {}), **item}
        return found

    def keep(self, video_id: str, background: bool = True) -> None:
        """Keep a listed video and download it. Also the way to try a failed download again."""
        with self._lock:
            row = self._known().get(video_id)
            if row is None:
                raise ValueError("Video không còn trong danh sách.")
        self._keep_row(row, background)

    def keep_from_browser(self, video: dict, background: bool = True) -> str:
        """Keep a video picked in the browser, which brings its own facts and download links."""
        video_id = str(video.get("video_id") or "")
        urls = list(dict.fromkeys(
            url for url in (video.get("download_url"), *(video.get("download_urls") or [])) if url
        ))
        if not video_id or not urls:
            raise ValueError("Video chưa có link tải. Mở video trên Douyin rồi bấm nút Relay lại.")
        text = str(video.get("description") or "").strip()
        text_vi = self._translate_now(text)
        now = self._now()
        create_time = int(video.get("create_time") or 0)
        likes, shares, collects = (int(video.get(key) or 0) for key in ("like_count", "share_count", "collect_count"))
        row = {
            "aweme_id": video_id, "desc": text, "author": str(video.get("author_nickname") or ""),
            "sec_uid": str(video.get("author_uid") or ""), "cover_url": str(video.get("thumbnail_url") or ""),
            "likes": likes, "comments": 0, "shares": shares, "collects": collects, "followers": 0,
            "duration_s": int(video.get("duration_ms") or 0) / 1000,
            "width": int(video.get("width") or 0), "height": int(video.get("height") or 0),
            "create_time": create_time, "already_used": False, "is_new": False, "found_at": round(now),
            "rate": 0, "desc_vi": text_vi, "download_urls": urls, "user_agent": str(video.get("user_agent") or ""),
        }
        if create_time:
            row["rate"] = (likes + shares + collects) / max((now - create_time) / 3600, 1)
        with self._lock:
            listed = next((item for item in self.videos if item["aweme_id"] == video_id), None)
            # The scan knows more about it; the browser's links are the newer ones.
            if listed:
                row = {**row, **listed, "download_urls": urls}
            kept = next((item for item in self.saved if item["aweme_id"] == video_id), None)
            if kept:
                # Pressing the button again also fills in what was missing the first time.
                kept.update({key: value for key, value in row.items() if value and not kept.get(key)})
                kept["download_urls"] = urls
                self._save("saved.json", self.saved)
        self._keep_row(row, background)
        return video_id

    def _keep_row(self, row: dict, background: bool) -> None:
        video_id = row["aweme_id"]
        with self._lock:
            old = next((item for item in self.saved if item["aweme_id"] == video_id), None)
            if old and old.get("save_state") != "failed":
                return
            entry = {**row, "desc_vi": self.translations.get(row.get("desc", ""), "") or row.get("desc_vi", ""),
                     "saved_at": round(self._now()), "save_state": "downloading", "save_progress": 0, "saved_path": ""}
            self.saved = [entry, *(item for item in self.saved if item["aweme_id"] != video_id)]
            self._save("saved.json", self.saved)
        if background:
            threading.Thread(target=self._fetch_kept, args=(video_id,), daemon=True, name="discovery-keep").start()
        else:
            self._fetch_kept(video_id)

    def _fetch_kept(self, video_id: str) -> None:
        destination = self.directory / "saved" / f"{video_id}.mp4"

        def mark(**changes) -> bool:
            with self._lock:
                entry = next((item for item in self.saved if item["aweme_id"] == video_id), None)
                if entry is None:
                    return False
                entry.update(changes)
                if "save_state" in changes:
                    self._save("saved.json", self.saved)
                return True

        try:
            item = self.items_for([video_id], 1)[0]
            path = self.downloader(item, destination, on_progress=lambda value: mark(save_progress=int(value)))
            if not mark(save_state="done", save_progress=100, saved_path=str(path)):
                destination.unlink(missing_ok=True)  # dropped while it was downloading
            else:
                self._read_missing_facts()
        except Exception as exc:
            logger.warning("[Khám phá] Không tải được video đã lưu %s: %s", video_id, exc)
            mark(save_state="failed", save_progress=0)

    @staticmethod
    def _lacks_facts(row: dict) -> bool:
        """A video kept from the browser may come without its length and size."""
        return row.get("save_state") == "done" and not (row.get("duration_s") and row.get("width") and row.get("height"))

    def _read_missing_facts(self) -> None:
        """Read the length and size from the downloaded file itself."""
        with self._lock:
            wanted = [(row["aweme_id"], row.get("saved_path", "")) for row in self.saved if self._lacks_facts(row)]
        for video_id, path in wanted:
            try:
                info = validate_video_file(path, require_audio=False)
            except Exception as exc:
                logger.warning("[Khám phá] Không đọc được thông tin video đã lưu %s: %s", video_id, exc)
                continue
            with self._lock:
                row = next((item for item in self.saved if item["aweme_id"] == video_id), None)
                if row is None:
                    continue
                row.update(duration_s=info["duration_seconds"], width=info["width"], height=info["height"])
                self._save("saved.json", self.saved)

    def forget(self, video_id: str) -> None:
        with self._lock:
            self.saved = [item for item in self.saved if item["aweme_id"] != video_id]
            self._save("saved.json", self.saved)
        # Only ever the app's own copy.
        if video_id.isalnum():
            (self.directory / "saved" / f"{video_id}.mp4").unlink(missing_ok=True)

    def play_urls(self, video_id: str) -> list[str]:
        """The links a listed video was read with, for watching it inside the app. They expire."""
        with self._lock:
            found = self._known().get(video_id)
            if found is None:
                raise ValueError("Video không còn trong danh sách.")
            return [url for url in found.get("download_urls") or [] if str(url).startswith("https://")]

    def send_to_publish(self, video_ids: list[str]) -> dict:
        """Hand chosen videos to the Publish page as a draft. Nothing is published here."""
        if self.selections is None:
            raise RuntimeError("Chưa kết nối được trang Đăng bài.")
        items = self.items_for(video_ids, MAX_SEND)
        channel = next((item["channel"] for item in items if item["channel"]), "")
        # A new draft would hide one the person has not finished.
        if self.selections.active() is not None:
            raise RuntimeError("Trang Đăng bài đang có một bản nháp Douyin. Hãy đăng hoặc hủy bản nháp đó trước.")
        session = self.selections.create(f"https://www.douyin.com/user/{channel or 'discovery'}")
        try:
            return self.selections.complete(session["id"], items)
        except Exception:
            self.selections.cancel(session["id"])
            raise

    def publish(self, items: list[dict], targets: tuple, batch_name: str = "") -> dict:
        """Publish listed videos as they are: the Publish side downloads them, then queues the jobs."""
        if self.selections is None:
            raise RuntimeError("Chưa kết nối được trang Đăng bài.")
        chosen = self.items_for([item.get("video_id") for item in items], MAX_SEND)
        channel = next((item["channel"] for item in chosen if item["channel"]), "")
        # A session of its own, so a draft waiting on the Publish page does not stand in the way.
        session = self.selections.create(f"https://www.douyin.com/user/{channel or 'discovery'}")
        try:
            self.selections.complete(session["id"], chosen)
            return self.selections.submit(session["id"], batch_name=batch_name, items=items, targets=targets)
        except Exception:
            self.selections.cancel(session["id"])
            raise

    def items_for(self, video_ids: list[str], limit: int) -> list[dict]:
        """What is needed to download listed videos. Raises when one is gone or has no link."""
        wanted = list(dict.fromkeys(str(value) for value in video_ids))
        if not wanted or len(wanted) > limit:
            raise ValueError(f"Hãy chọn từ 1 đến {limit} video.")
        with self._lock:
            known = self._known()
            items = []
            for aweme_id in wanted:
                found = known.get(aweme_id)
                if found is None:
                    raise ValueError(f"Video {aweme_id} không còn trong danh sách. Hãy chọn lại.")
                items.append({
                    "channel": found.get("sec_uid", ""),
                    "video_id": aweme_id,
                    "source_url": f"https://www.douyin.com/video/{aweme_id}",
                    "description": found.get("desc", ""),
                    "author_nickname": found.get("author", ""),
                    "create_time": found.get("create_time", 0),
                    "duration_ms": int(found.get("duration_s", 0) * 1000),
                    "like_count": found.get("likes", 0),
                    "thumbnail_url": found.get("cover_url", ""),
                    "download_urls": found.get("download_urls") or [],
                    "referer": "https://www.douyin.com/",
                    "user_agent": found.get("user_agent", ""),
                    # What the app shows about the video, kept with an edit after a new scan replaces the list.
                    "info": {
                        **{key: found.get(key, 0) for key in ("likes", "shares", "collects", "create_time", "duration_s")},
                        "desc": found.get("desc", ""),
                        "desc_vi": self.translations.get(found.get("desc", ""), "") or found.get("desc_vi", ""),
                        "author": found.get("author", ""),
                    },
                    # The kept copy, when there is one: it works after the links have expired.
                    "local_path": found.get("saved_path", ""),
                })
        if any(not item["download_urls"] and not item["local_path"] for item in items):
            raise ValueError("Có video chưa có link tải. Hãy quét lại rồi chọn tiếp.")
        return items

    def _translate_now(self, text: str) -> str:
        """Vietnamese for one description that just arrived, so it shows with the video."""
        if not text or self.translator is None or text in self.translations:
            return self.translations.get(text, "")
        try:
            return (self.translator([text]) or {}).get(text, "")
        except Exception as exc:
            logger.warning("[Khám phá] Không dịch được mô tả: %s", exc)
            return ""

    # -- automatic runs -----------------------------------------------------

    def translate_soon(self) -> None:
        """Translate the listed descriptions that have no translation yet, without making anyone wait."""
        if self.translator is None:
            return
        with self._lock:
            if self._translating:
                # A pass is running: it goes round again for what was listed since it began.
                self._translate_again = True
                return
            self._translating = True
        threading.Thread(target=self._translate_pass, daemon=True, name="discovery-translate").start()

    def _translate_pass(self) -> None:
        try:
            while True:
                with self._lock:
                    self._translate_again = False
                    wanted = list(dict.fromkeys(
                        item.get("desc", "") for item in self.videos
                        if item.get("desc") and item["desc"] not in self.translations
                    ))
                for start in range(0, len(wanted), TRANSLATE_BATCH):
                    batch = wanted[start:start + TRANSLATE_BATCH]
                    try:
                        done = self.translator(batch)
                    except Exception as exc:
                        logger.warning("[Khám phá] Không dịch được mô tả: %s", exc)
                        done = {}
                    if not done:
                        # The service is refusing or offline: leave the rest for the next pass.
                        break
                    with self._lock:
                        self.translations.update({text: result for text, result in done.items() if result})
                        self._save_translations()
                with self._lock:
                    if not self._translate_again:
                        self._translating = False
                        return
        except BaseException:
            with self._lock:
                self._translating = False
            raise

    def _save_translations(self) -> None:
        """Keeps the translations of the listed videos only, so the file does not grow for ever."""
        listed = {item.get("desc", "") for item in self.videos}
        self.translations = {text: done for text, done in self.translations.items() if text in listed}
        self._save("translations.json", self.translations)

    def start_scheduler(self) -> None:
        self.translate_soon()
        if self._scheduler is not None:
            return

        def loop() -> None:
            while not self._scheduler_stop.wait(15):
                self.run_if_due()

        self._scheduler = threading.Thread(target=loop, daemon=True, name="douyin-discovery-scheduler")
        self._scheduler.start()

    def run_if_due(self) -> bool:
        with self._lock:
            if not self.settings["auto_enabled"] or self._status["busy"] or self._now() < self._next_run_at:
                return False
            # Set now, so a search that cannot start is not retried every few seconds.
            self._next_run_at = self._now() + self.settings["search_hours"] * 3600
        try:
            self.run("search")
        except (ValueError, RuntimeError) as exc:
            logger.warning("[Khám phá] Không chạy tự động được: %s", exc)
            return False
        return True

    # -- the work -------------------------------------------------------------

    def _message(self, text: str) -> None:
        with self._lock:
            self._status["message"] = text

    def _work(self, action: str) -> None:
        error = ""
        summary = ""
        try:
            summary = self._perform(action)
        except DiscoveryStopped as exc:
            error = str(exc)
            with self._lock:
                if self.settings["auto_enabled"]:
                    self.settings = clean_settings(self.settings, {"auto_enabled": False})
                    self._save("settings.json", self.settings)
                    error += " Đã tắt chế độ tự động để bảo vệ tài khoản."
        except Exception as exc:
            logger.exception("[Khám phá] Tác vụ %s thất bại", action)
            error = str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__
        finally:
            with self._lock:
                if action == "search":
                    self._next_run_at = self._now() + self.settings["search_hours"] * 3600
                if self._cancel.is_set():
                    summary = "Đã dừng."
                self._status = {"busy": False, "task": action, "message": summary, "error": error}
            if error:
                logger.warning("[Khám phá] %s", error)

    def _perform(self, action: str) -> str:
        profile_id = self.settings["profile_id"]
        try:
            return self._in_browser(action, profile_id)
        except VerificationNeeded as exc:
            outcome = self._let_user_verify(profile_id, exc)
            raise DiscoveryStopped(f"{exc} {outcome}".strip()) from exc

    def _let_user_verify(self, profile_id: str, needed: VerificationNeeded) -> str:
        """Open the refused search in a window for the user. What happened, in words."""
        if self._cancel.is_set():
            return ""
        self._message("Douyin yêu cầu xác minh. Hãy tự giải captcha trong cửa sổ vừa mở, xong thì đóng cửa sổ (tối đa 5 phút).")
        tab, sort_type, publish_time = needed.search
        passed = None
        try:
            with self.collector.session(profile_id, self._cancel, headed=True) as page:
                passed = page.wait_for_verification(
                    needed.keyword, tab=tab, sort_type=sort_type, publish_time=publish_time,
                    timeout_seconds=VERIFY_TIMEOUT_SECONDS,
                )
        except Exception:
            # Closing a window the user already closed can fail; that is not a failure to open it.
            if passed is None:
                logger.exception("[Khám phá] Không mở được cửa sổ xác minh")
                return "Không mở được cửa sổ để bạn xác minh."
        if passed:
            return "Trang đã trả kết quả trở lại. Bấm Quét video khi bạn muốn quét tiếp."
        return "Cửa sổ xác minh đã đóng mà trang chưa trả kết quả."

    def _in_browser(self, action: str, profile_id: str) -> str:
        with self.collector.session(profile_id, self._cancel, headed=action == "login") as page:
            if action == "login":
                if page.logged_in():
                    return "Profile này đã đăng nhập Douyin."
                self._message("Hãy quét mã QR trong cửa sổ vừa mở (tối đa 5 phút).")
                if page.wait_for_login(LOGIN_TIMEOUT_SECONDS):
                    return "Đã đăng nhập Douyin."
                if self._cancel.is_set():
                    return ""
                raise RuntimeError("Hết thời gian chờ, chưa đăng nhập Douyin.")
            if not page.logged_in():
                report_account_issue(profile_id, "douyin", "tracking", "Hồ sơ cần đăng nhập Douyin.", kind="login")
                raise DiscoveryStopped("Profile chưa đăng nhập Douyin. Hãy bấm Đăng nhập Douyin.")
            return self._scan(page)

    def _scan(self, page) -> str:
        """Search every keyword and replace the list with what was found.

        The old list stays until the first answer arrives, so a scan that cannot run does not
        leave an empty table. After that the table fills as pages come in.
        """
        settings = deepcopy(self.settings)
        keywords = settings["keywords"]
        skip_seen = settings["skip_seen"]
        tab = settings["tab"]
        sort_type, publish_time, clicks = filter_plan(settings)
        started = self._now()
        # What counts as already seen is fixed before this scan adds anything.
        with self._lock:
            before = set(self.seen)
            self.meta["last_search_at"] = round(started)
            self._save("meta.json", self.meta)
        taken: dict[str, list[Candidate]] = {}
        skipped: set[str] = set()
        unanswered = 0
        replaced = False

        for step, keyword in enumerate(keywords):
            if self._cancel.is_set():
                break
            if step:
                page.pause(6, 12)
                if self._cancel.is_set():
                    break
            label = f"Đang tìm {step + 1}/{len(keywords)}: {keyword}"
            self._message(label)
            # A video another keyword already gave is listed once.
            elsewhere = {item.aweme_id for other, items in taken.items() if other != keyword for item in items}

            def progress(candidates: list[Candidate]) -> None:
                nonlocal replaced
                taken[keyword] = [
                    item for item in candidates
                    if not item.is_ad and item.aweme_id not in elsewhere
                    and not (skip_seen and item.aweme_id in before)
                ]
                if skip_seen:
                    skipped.update(item.aweme_id for item in candidates if item.aweme_id in before)
                self._publish_list(taken, before)
                self.translate_soon()
                replaced = True
                self._message(f"{label} · đã có {sum(map(len, taken.values()))} video")

            result = page.search(
                keyword,
                tab=tab,
                sort_type=sort_type,
                publish_time=publish_time,
                enough=lambda candidates: len(candidates) >= READ_AT_MOST,
                progress=progress,
                clicks=clicks,
            )
            if result.blocked:
                message = f"Douyin chặn tìm kiếm: {result.blocked}."
                if "verify" in result.blocked:
                    report_account_issue(self.settings["profile_id"], "douyin", "tracking", "Douyin yêu cầu xác minh.",
                                         kind="verification")
                    raise VerificationNeeded(message, keyword, (tab, sort_type, publish_time))
                raise DiscoveryStopped(message)
            if result.unapplied and not self._cancel.is_set():
                raise VerificationNeeded(
                    f"Không bấm được bộ lọc “{result.unapplied}”, có thể captcha đang che trang.",
                    keyword, (tab, sort_type, publish_time))
            if not result.answered:
                # A captcha page can show without any search response at all.
                unanswered += 1
                if not self._cancel.is_set() and (unanswered >= 2 or len(keywords) == 1):
                    raise VerificationNeeded(
                        "Trang tìm kiếm không trả dữ liệu, có thể Douyin đang yêu cầu xác minh.",
                        keyword, (tab, sort_type, publish_time))
                continue
            unanswered = 0
            progress(result.candidates)

        if not replaced:
            return ""
        with self._lock:
            parts = [f"Quét xong: {len(self.videos)} video"]
        if skipped:
            parts.append(f"đã bỏ {len(skipped)} video quét trước đó")
        return " · ".join(parts)

    def _publish_list(self, taken: dict[str, list[Candidate]], before: set[str]) -> None:
        """Make what this scan has so far the list shown.

        Each keyword's videos keep the order they were found in, and the keywords take turns,
        so the top of every search box page is near the top.
        """
        now = self._now()
        rows: list[dict] = []
        by_id: dict[str, dict] = {}
        for position in range(max((len(items) for items in taken.values()), default=0)):
            for keyword, items in taken.items():
                if position >= len(items):
                    continue
                item = items[position]
                if item.aweme_id in by_id:
                    continue
                row = {**asdict(item), "keywords": [keyword],
                       "rate": hourly_rate(item, now), "is_new": item.aweme_id not in before,
                       "found_at": round(now)}
                by_id[item.aweme_id] = row
                rows.append(row)
        with self._lock:
            self.videos = rows[:MAX_RESULTS]
            for row in self.videos:
                self.seen.setdefault(row["aweme_id"], now)
            self.seen = {key: seen_at for key, seen_at in self.seen.items() if now - seen_at < SEEN_DAYS * 86400}
            self._save("videos.json", self.videos)
            self._save("seen.json", self.seen)
