"""Auto comments and auto replies.

A **rule** finds work: the comments under the account's own posts (auto reply), or posts found by keyword, by link
or on the account itself (auto comment). For each new find it writes a **task**: one comment, composed from the
rule's templates or by the AI, which first reads the comments already under the post to fit in with them. With review
on (the default) the task waits as a draft until a person approves it. A single worker thread then sends pending tasks
one at a time, through the profile's browser.

Limits that keep an account safe, all enforced again right before each send:
* a daily cap per rule, and a daily and hourly cap per account (profile + platform);
* a minimum gap between two comments of the same account, with random jitter and an occasional longer rest;
* quiet hours (by default 23:00 to 07:00 on this computer) when nothing is sent;
* the same post gets at most one top-level comment per account, the same comment at most one reply;
* a comment whose send may have gone through ("uncertain") is never sent again on its own;
* a sign-in page or a locked account stops that account until a person clicks "Tiếp tục";
* three failures in a row pause the rule.

Keeping CAPTCHAs away (learned from how Creator Hub paces accounts):
* a scan opens only the posts whose comment count changed since the last read (each is still read in full every few
  hours), with a random pause between two posts and a longer one every few posts;
* a long stretch of browser work earns the account a short rest;
* a CAPTCHA first shows the browser window and asks the person to solve it (Relay never solves one); left unsolved,
  the account rests for 30 minutes, then 2, 6 and 24 hours on each CAPTCHA after, and three calm runs bring it back
  to normal; two accounts on the same network meeting a CAPTCHA within 15 minutes rest every account on it.
"""
from __future__ import annotations
from core.account_alerts import (
    AccountVerificationRequired, account_activity, clear_account_issue, report_account_issue,
    require_verified_account, verification_hold, verification_message,
)

import asyncio
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any, Callable

from application.engagement import comment_ai
from application.engagement.comment_store import TERMINAL, CommentStore
from application.engagement.comment_text import (
    MAX_LENGTH,
    MAX_TEMPLATE_LENGTH,
    MAX_TEMPLATES,
    PLATFORM_LABELS,
    PLATFORMS,
    CommentTextError,
    clean_inline,
    finalize_comment,
    keywords_match,
    parse_keywords,
    pick_template,
    validate_keywords,
)
from core.utils import logger
from profile_automation.commenters.base import (
    Comment,
    CommentBlocked,
    CommentUnavailable,
    NotSupported,
    Post,
    captcha_waiter,
    normalize_post_url,
    set_window_state,
    wait_until_solved,
    window_state,
)

MODES = ("auto_reply", "auto_comment")
TARGETS = ("own_posts", "keyword", "urls")
COMPOSE_MODES = ("template", "ai", "ai_fallback")
SCOPES = ("all", "top_only", "reply_only")
RESERVED = {"draft", "pending", "sending", "uncertain", "done"}
SENT = {"sending", "uncertain", "done"}
TASK_STATUSES = ("draft", "pending", "sending", "uncertain", "done", "failed", "canceled")

DEFAULT_SETTINGS: dict[str, Any] = {
    "enabled": True,
    "quiet_start": 23,
    "quiet_end": 7,
    "account_daily_cap": 30,
    "account_hourly_cap": 8,
    "min_gap_seconds": 90,
}
SETTING_RANGES = {
    "quiet_start": (0, 23),
    "quiet_end": (0, 23),
    "account_daily_cap": (1, 200),
    "account_hourly_cap": (1, 60),
    "min_gap_seconds": (30, 3600),
}
RULE_NUMBERS = {
    # name: (default, low, high)
    "daily_cap": (20, 1, 200),
    "max_per_run": (5, 1, 20),
    "interval_minutes": (30, 10, 1440),
    "recent_posts": (5, 1, 20),
    "min_length": (0, 0, 200),
    "max_age_hours": (0, 0, 720),
    "max_chars": (0, 0, 500),
}
MAX_RULE_FAILURES = 3
ACCOUNT_CACHE_SECONDS = 24 * 3600
BUSY_RETRY_SECONDS = 120
TICK_SECONDS = 15
BROWSER_TIMEOUT_SECONDS = 300
MAX_POST_URLS = 50
MAX_SEARCH_KEYWORDS = 3
THREAD_READ = comment_ai.THREAD_LINES  # comments read under a post before the AI comments on it: no more than it is shown

# Pacing of reads inside one run, and of browser work across runs.
READ_GAP_SECONDS = (6.0, 15.0)  # between two posts read in one run
READ_REST_EVERY = 6  # posts read before a longer pause
READ_REST_SECONDS = (25.0, 50.0)
RECHECK_UNCHANGED_SECONDS = 3 * 3600  # a post whose count did not move is still read in full this often
SEEN_POSTS_KEPT = 200
SESSION_OPERATIONS = 15  # page loads in one stretch of work before the account rests
SESSION_IDLE_SECONDS = 600  # a pause this long ends the stretch
SESSION_REST_SECONDS = (90.0, 210.0)
# CAPTCHAs.
CAPTCHA_WAIT_SECONDS = 300  # how long the window waits for a person to solve one
COOLDOWN_KINDS = {"captcha", "verification"}
COOLDOWN_STEPS = (1800, 7200, 21600, 86400)
RECOVERY_RUNS = 3
NETWORK_WINDOW_SECONDS = 900
NETWORK_ACCOUNTS = 2
NETWORK_COOLDOWN_SECONDS = 7200


class ProfileBusy(RuntimeError):
    """Another job (an upload, a sign-in check) has this profile's browser right now."""


BrowserRunner = Callable[..., Any]


def _run_coroutine(coroutine):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="comment-loop") as pool:
        return pool.submit(asyncio.run, coroutine).result()


def default_browser_runner(load_profile: Callable[[str], dict]) -> BrowserRunner:
    """Runs ``operation(adapter, page)`` in the profile's browser, holding the profile's browser lock."""

    def run(profile_id: str, platform: str, operation, *, timeout: float = BROWSER_TIMEOUT_SECONDS):
        import core.config as config
        from profile_automation.commenters import adapter_for
        from services.browser.async_browser import AsyncBrowserHub
        from services.browser.browser_profile_service import browser_provider
        from services.browser.profile_browser_lock import try_hold_profile_browser

        profile = load_profile(profile_id)
        if browser_provider(profile) == "local_chromium":
            browser_id = profile_id
        else:
            browser_id = str((profile.get(platform) or {}).get("gemlogin_profile_id") or profile_id).strip()
        adapter = adapter_for(platform)

        async def main():
            async with AsyncBrowserHub() as hub:
                async with hub.connect(browser_id, config.API_URL, profile_config=profile) as session:
                    page = await session.new_page()
                    try:
                        return await asyncio.wait_for(operation(adapter, page), timeout)
                    finally:
                        try:
                            await page.close()
                        except Exception:  # noqa: BLE001 - the page may already be gone with its browser
                            pass

        with try_hold_profile_browser(profile_id) as free:
            if not free:
                raise ProfileBusy("Hồ sơ đang bận (đang đăng video hoặc kiểm tra đăng nhập).")
            return _run_coroutine(main())

    return run


# -- small helpers ------------------------------------------------------------------------------------------------
def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def _clock(ts: float) -> str:
    moment = datetime.fromtimestamp(ts)
    return moment.strftime("%H:%M") if moment.date() == datetime.now().date() else moment.strftime("%H:%M %d/%m")


def _block_active(block: dict | None, now: float) -> bool:
    """A block without an end waits for "Tiếp tục"; one with an end lifts by itself once that time has passed."""
    if not block:
        return False
    until = block.get("until")
    return not until or _ts(until) > now


def _held(data: dict, key: str, now: float) -> bool:
    """The account must not open its browser right now: blocked, or resting after a long stretch of work."""
    if _block_active(data["blocks"].get(key), now):
        return True
    return _ts((data.get("pace") or {}).get(key, {}).get("rest_until")) > now


def _ts(value: Any) -> float:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _clamp(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _account_key(profile_id: str, platform: str) -> str:
    return f"{profile_id}:{platform}"


def _post_key(platform: str, post: dict) -> str:
    return str(post.get("id") or "") or str(post.get("url") or "")


def dedup_key(task: dict) -> str:
    """What a task is about: a post for a comment, a comment for a reply, per account."""
    account = _account_key(task.get("profile_id", ""), task.get("platform", ""))
    target = task.get("target_comment") or {}
    if target.get("id"):
        return f"reply:{account}:{target['id']}"
    return f"comment:{account}:{task.get('post_key') or task.get('post_url')}"


def in_quiet_hours(ts: float, start: int, end: int) -> bool:
    if start == end:
        return False
    hour = datetime.fromtimestamp(ts).hour
    return hour >= start or hour < end if start > end else start <= hour < end


def quiet_end_after(ts: float, start: int, end: int) -> float:
    """The first moment at or after ``ts`` outside quiet hours."""
    if not in_quiet_hours(ts, start, end):
        return ts
    moment = datetime.fromtimestamp(ts).replace(minute=0, second=0, microsecond=0)
    for _ in range(25):
        moment += timedelta(hours=1)
        if not in_quiet_hours(moment.timestamp(), start, end):
            return moment.timestamp()
    return ts


class CommentService:
    def __init__(
        self,
        store: CommentStore | None = None,
        *,
        profiles=None,
        browser: BrowserRunner | None = None,
        ai: Callable[..., str] | None = None,
        clock: Callable[[], float] = time.time,
        rng: random.Random | None = None,
        notify: Callable[[str, str], Any] | None = None,
    ):
        self.store = store or CommentStore()
        self.profiles = profiles
        self._browser = browser or default_browser_runner(self._load_profile)
        self._ai = ai or comment_ai.generate_comment
        self._now = clock
        self._rng = rng or random.SystemRandom()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread_lock = threading.Lock()
        self._run_requests: list[str] = []
        self._activity = ""
        self._recovered = False
        self._notify = notify
        self._attention: dict[str, Any] | None = None  # a CAPTCHA waiting for a person right now
        self.read_gap = READ_GAP_SECONDS
        self.read_rest = READ_REST_SECONDS
        self.captcha_wait_seconds = CAPTCHA_WAIT_SECONDS

    # -- profiles -----------------------------------------------------------------------------------------------
    def _load_profile(self, profile_id: str) -> dict:
        if self.profiles is None:
            from application.tracking.profile_management_service import ProfileManagementService

            self.profiles = ProfileManagementService()
        return self.profiles.load(str(profile_id))

    def _profile_name(self, profile_id: str) -> str:
        try:
            return str(self._load_profile(profile_id).get("name") or f"Hồ sơ {profile_id}")
        except Exception:  # noqa: BLE001 - a deleted profile still shows its tasks
            return f"Hồ sơ {profile_id}"

    def _check_profile(self, profile_id: Any) -> str:
        value = str(profile_id or "").strip()
        if not value.isdigit():
            raise ValueError("Hãy chọn hồ sơ.")
        try:
            self._load_profile(value)
        except FileNotFoundError:
            raise ValueError(f"Không tìm thấy hồ sơ {value}.") from None
        return value

    # -- settings -----------------------------------------------------------------------------------------------
    def settings(self) -> dict[str, Any]:
        stored = self.store.read(lambda data: data.get("settings") or {})
        return {**DEFAULT_SETTINGS, **{key: stored[key] for key in DEFAULT_SETTINGS if key in stored}}

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        if "enabled" in payload:
            clean["enabled"] = bool(payload["enabled"])
        for key, (low, high) in SETTING_RANGES.items():
            if key in payload:
                clean[key] = _clamp(payload[key], DEFAULT_SETTINGS[key], low, high)

        def write(data):
            data.setdefault("settings", {}).update(clean)

        self.store.update(write)
        self._wake.set()
        return self.settings()

    # -- rules ----------------------------------------------------------------------------------------------------
    def normalize_rule(self, payload: dict[str, Any], existing: dict | None = None) -> dict[str, Any]:
        base = dict(existing or {})
        merged = {**base, **{key: value for key, value in payload.items() if value is not None}}
        platform = str(merged.get("platform") or "")
        if platform not in PLATFORMS:
            raise ValueError("Hãy chọn nền tảng.")
        mode = str(merged.get("mode") or "auto_reply")
        if mode not in MODES:
            raise ValueError("Kiểu quy tắc không hợp lệ.")
        target = str(merged.get("target") or ("own_posts" if mode == "auto_reply" else "keyword"))
        if target not in TARGETS:
            raise ValueError("Nguồn bài đăng không hợp lệ.")
        if mode == "auto_reply" and target == "keyword":
            raise ValueError("Trả lời tự động chỉ dùng cho bài của chính tài khoản hoặc các link đã chọn.")
        compose = str(merged.get("compose") or "ai_fallback")
        if compose not in COMPOSE_MODES:
            raise ValueError("Cách soạn nội dung không hợp lệ.")
        scope = str(merged.get("scope") or "all")
        if scope not in SCOPES:
            raise ValueError("Phạm vi bình luận không hợp lệ.")

        templates = merged.get("templates") or []
        if isinstance(templates, str):
            templates = templates.split("\n")
        templates = [str(item).strip() for item in templates if str(item or "").strip()]
        if len(templates) > MAX_TEMPLATES:
            raise ValueError(f"Tối đa {MAX_TEMPLATES} mẫu câu.")
        if any(len(item) > MAX_TEMPLATE_LENGTH for item in templates):
            raise ValueError(f"Mỗi mẫu câu tối đa {MAX_TEMPLATE_LENGTH} ký tự.")
        if compose == "template" and not templates:
            raise ValueError("Cách soạn \"Chỉ mẫu câu\" cần ít nhất một mẫu câu.")

        keywords = parse_keywords(merged.get("keywords") or [])
        if target == "keyword" and not keywords:
            raise ValueError("Hãy nhập ít nhất một từ khóa để tìm bài.")
        if target == "keyword" and platform == "facebook":
            raise ValueError("Facebook chưa hỗ trợ tìm bài theo từ khóa; hãy dán link bài.")
        post_urls: list[str] = []
        for raw in merged.get("post_urls") or []:
            if not str(raw or "").strip():
                continue
            try:
                url = normalize_post_url(platform, raw)
            except ValueError as exc:
                raise ValueError(str(exc)) from None
            if url not in post_urls:
                post_urls.append(url)
        if target == "urls" and not post_urls:
            raise ValueError("Hãy dán ít nhất một link bài đăng.")
        if len(post_urls) > MAX_POST_URLS:
            raise ValueError(f"Tối đa {MAX_POST_URLS} link bài đăng.")

        match_mode = str(merged.get("match_mode") or "all")
        include = parse_keywords(merged.get("include") or [])
        exclude = parse_keywords(merged.get("exclude") or [])
        try:
            validate_keywords(match_mode, include)
        except CommentTextError as exc:
            raise ValueError(str(exc)) from None

        # ``ai_styles`` holds one or more voices (each comment takes one of them); ``ai_style`` is what older versions
        # stored, kept as the first.
        voices, language = comment_ai.split_voices(
            merged.get("ai_styles") or [merged.get("ai_style") or ""], str(merged.get("language") or "")
        )

        now = _iso(self._now())
        rule = {
            "id": str(base.get("id") or uuid.uuid4().hex[:12]),
            "name": clean_inline(merged.get("name") or "")[:80] or f"{PLATFORM_LABELS[platform]} - "
            + ("Trả lời bình luận" if mode == "auto_reply" else "Tự bình luận"),
            "profile_id": self._check_profile(merged.get("profile_id")),
            "platform": platform,
            "mode": mode,
            "target": target,
            "keywords": keywords,
            "post_urls": post_urls,
            "compose": compose,
            "templates": templates,
            "ai_style": voices[0],
            "ai_styles": voices,
            "language": language,
            "read_context": bool(merged.get("read_context", True)),
            "ai_extra": clean_inline(merged.get("ai_extra") or "")[:400],
            "allow_links": bool(merged.get("allow_links", False)),
            "match_mode": match_mode,
            "include": include,
            "exclude": exclude,
            "scope": scope,
            "require_review": bool(merged.get("require_review", True)),
            "enabled": bool(merged.get("enabled", False)),
            "created_at": base.get("created_at") or now,
            "updated_at": now,
            "last_run_at": base.get("last_run_at") or "",
            "next_run_at": base.get("next_run_at") or "",
            "last_result": base.get("last_result") or "",
            "last_error": base.get("last_error") or "",
            "paused_reason": base.get("paused_reason") or "",
            "failures": int(base.get("failures") or 0),
        }
        for key, (default, low, high) in RULE_NUMBERS.items():
            rule[key] = _clamp(merged.get(key, default), default, low, high)
        return rule

    def save_rule(self, payload: dict[str, Any]) -> dict[str, Any]:
        rule_id = str(payload.get("id") or "")
        existing = self.store.read(lambda data: data["rules"].get(rule_id)) if rule_id else None
        if rule_id and existing is None:
            raise LookupError("Không tìm thấy quy tắc.")
        rule = self.normalize_rule(payload, existing)
        if rule["enabled"] and not rule["next_run_at"]:
            rule["next_run_at"] = _iso(self._now())

        def write(data):
            data["rules"][rule["id"]] = rule
            return rule

        saved = self.store.update(write)
        self._wake.set()
        return saved

    def delete_rule(self, rule_id: str) -> None:
        def write(data):
            if data["rules"].pop(rule_id, None) is None:
                raise LookupError("Không tìm thấy quy tắc.")
            now = _iso(self._now())
            for task in data["tasks"].values():
                if task.get("rule_id") == rule_id and task.get("status") in {"draft", "pending"}:
                    task.update(status="canceled", error="Quy tắc đã bị xóa.", updated_at=now)

        self.store.update(write)

    def set_rule_enabled(self, rule_id: str, enabled: bool) -> dict[str, Any]:
        def write(data):
            rule = data["rules"].get(rule_id)
            if rule is None:
                raise LookupError("Không tìm thấy quy tắc.")
            rule["enabled"] = bool(enabled)
            rule["updated_at"] = _iso(self._now())
            if enabled:
                rule.update(paused_reason="", failures=0, next_run_at=_iso(self._now()))
            return rule

        rule = self.store.update(write)
        self._wake.set()
        return rule

    def run_rule_now(self, rule_id: str) -> None:
        if not self.store.read(lambda data: rule_id in data["rules"]):
            raise LookupError("Không tìm thấy quy tắc.")
        with self._thread_lock:
            if rule_id not in self._run_requests:
                self._run_requests.append(rule_id)
        self._wake.set()

    # -- tasks ----------------------------------------------------------------------------------------------------
    def _task(self, data: dict, task_id: str) -> dict:
        task = data["tasks"].get(task_id)
        if task is None:
            raise LookupError("Không tìm thấy bình luận.")
        return task

    def create_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        """A comment or reply a person wrote (or picked from an AI suggestion) in the app."""
        profile_id = self._check_profile(payload.get("profile_id"))
        platform = str(payload.get("platform") or "")
        if platform not in PLATFORMS:
            raise ValueError("Hãy chọn nền tảng.")
        post_url = normalize_post_url(platform, payload.get("post_url"))
        try:
            content = finalize_comment(payload.get("content") or "", platform, allow_links=True, trim=False)
        except CommentTextError as exc:
            raise ValueError(str(exc)) from None
        target = payload.get("target_comment") or None
        if target:
            target = self._clean_target(target, post_url)
        now = self._now()
        task = self._new_task(
            rule_id="",
            profile_id=profile_id,
            platform=platform,
            post={"url": post_url, "id": "", "text": clean_inline(payload.get("post_text") or "")[:600]},
            target=target,
            content=content,
            source="manual",
            status="pending" if payload.get("send", True) else "draft",
            scheduled_at=now,
        )
        key = dedup_key(task)

        def write(data):
            if not payload.get("force"):
                for other in data["tasks"].values():
                    if other.get("status") in RESERVED - {"draft"} and dedup_key(other) == key:
                        what = "trả lời bình luận này" if target else "bình luận bài này"
                        raise RuntimeError(f"Tài khoản đã {what} rồi (hoặc đang chờ gửi).")
            data["tasks"][task["id"]] = task
            return task

        saved = self.store.update(write)
        self._wake.set()
        return saved

    def queue_first_comment(self, *, profile_id: str, platform: str, post_url: str, content: str, delay_seconds: float) -> dict | None:
        """The profile's first comment under a post Relay just published, due ``delay_seconds`` from now.

        None when the account already commented that post (a retried upload that found its earlier post).
        """
        profile_id = self._check_profile(profile_id)
        if platform not in PLATFORMS:
            raise ValueError(f"Nền tảng không được hỗ trợ: {platform}")
        post_url = normalize_post_url(platform, post_url)
        try:
            text = finalize_comment(content, platform, allow_links=True, trim=False)
        except CommentTextError as exc:
            raise ValueError(str(exc)) from None
        task = self._new_task(
            rule_id="",
            profile_id=profile_id,
            platform=platform,
            post={"url": post_url, "id": ""},
            target=None,
            content=text,
            source="first_comment",
            status="pending",
            scheduled_at=self._now() + max(0.0, float(delay_seconds or 0)),
        )
        key = dedup_key(task)

        def write(data):
            for other in data["tasks"].values():
                if other.get("status") in RESERVED - {"draft"} and dedup_key(other) == key:
                    return None
            data["tasks"][task["id"]] = task
            return task

        saved = self.store.update(write)
        self._wake.set()
        return saved

    @staticmethod
    def _clean_target(target: dict, post_url: str) -> dict:
        comment_id = clean_inline(target.get("id") or "")[:80]
        if not comment_id:
            raise ValueError("Thiếu mã bình luận cần trả lời.")
        return {
            "id": comment_id,
            "text": str(target.get("text") or "")[:1000],
            "author": clean_inline(target.get("author") or "")[:80],
            "author_id": clean_inline(target.get("author_id") or "")[:80],
            "created_at": int(target.get("created_at") or 0),
            "is_reply": bool(target.get("is_reply")),
            "parent_id": clean_inline(target.get("parent_id") or "")[:80],
            "post_url": post_url,
        }

    def _new_task(
        self, *, rule_id, profile_id, platform, post, target, content, source, status, scheduled_at,
        ai_error="", voice="", context_count=0,
    ) -> dict:
        now = _iso(self._now())
        return {
            "id": uuid.uuid4().hex[:14],
            "rule_id": rule_id,
            "profile_id": profile_id,
            "platform": platform,
            "kind": "reply" if target else "comment",
            "post_url": post["url"],
            "post_key": post.get("id") or post["url"],
            "post_text": str(post.get("text") or "")[:600],
            "target_comment": target,
            "content": content,
            "source": source,
            "ai_error": ai_error,
            "voice": voice,
            "context_count": context_count,
            "status": status,
            "scheduled_at": _iso(scheduled_at) if status == "pending" else "",
            "attempts": 0,
            "submitted": False,
            "error": "",
            "result": {},
            "created_at": now,
            "updated_at": now,
            "done_at": "",
        }

    def update_task(self, task_id: str, content: str) -> dict[str, Any]:
        def write(data):
            task = self._task(data, task_id)
            if task["status"] not in {"draft", "pending", "failed"}:
                raise RuntimeError("Chỉ sửa được bình luận chưa gửi.")
            rule = data["rules"].get(task.get("rule_id") or "")
            allow_links = True if not rule else bool(rule.get("allow_links"))
            try:
                task["content"] = finalize_comment(content, task["platform"], allow_links=allow_links, trim=False)
            except CommentTextError as exc:
                raise ValueError(str(exc)) from None
            if task["source"] != "manual" and not task["source"].endswith("+edited"):
                task["source"] += "+edited"
            task["updated_at"] = _iso(self._now())
            return task

        return self.store.update(write)

    def approve(self, task_ids: list[str]) -> int:
        def write(data):
            ready = [data["tasks"][tid] for tid in task_ids if data["tasks"].get(tid, {}).get("status") == "draft"]
            ready = [task for task in ready if str(task.get("content") or "").strip()]
            by_account: dict[str, list[dict]] = {}
            for task in ready:
                by_account.setdefault(_account_key(task["profile_id"], task["platform"]), []).append(task)
            now = _iso(self._now())
            for tasks in by_account.values():
                times = self._schedule_times(data, tasks[0]["profile_id"], tasks[0]["platform"], len(tasks))
                for task, when in zip(tasks, times):
                    task.update(status="pending", scheduled_at=_iso(when), updated_at=now, error="")
            return len(ready)

        count = self.store.update(write)
        self._wake.set()
        return count

    def cancel(self, task_ids: list[str]) -> int:
        def write(data):
            count = 0
            now = _iso(self._now())
            for task_id in task_ids:
                task = data["tasks"].get(task_id)
                if task and task["status"] in {"draft", "pending"}:
                    task.update(status="canceled", updated_at=now)
                    count += 1
            return count

        return self.store.update(write)

    def retry(self, task_id: str, *, checked: bool = False) -> dict[str, Any]:
        """Send a failed task again. An uncertain one needs ``checked``: the person looked and it is not there."""

        def write(data):
            task = self._task(data, task_id)
            if task["status"] == "uncertain" and not checked:
                raise RuntimeError("Bình luận này có thể đã lên. Hãy kiểm tra trên bài trước, rồi xác nhận gửi lại.")
            if task["status"] not in {"failed", "uncertain", "canceled"}:
                raise RuntimeError("Chỉ gửi lại được bình luận lỗi, chưa chắc hoặc đã hủy.")
            task.update(status="pending", scheduled_at=_iso(self._now()), submitted=False, error="", updated_at=_iso(self._now()))
            return task

        task = self.store.update(write)
        self._wake.set()
        return task

    def mark_done(self, task_id: str) -> dict[str, Any]:
        """The person checked: the uncertain comment is on the post."""

        def write(data):
            task = self._task(data, task_id)
            if task["status"] != "uncertain":
                raise RuntimeError("Chỉ xác nhận được bình luận đang \"chưa chắc\".")
            now = _iso(self._now())
            task.update(status="done", error="", updated_at=now, done_at=task.get("done_at") or now)
            return task

        return self.store.update(write)

    def send_now(self, task_id: str) -> dict[str, Any]:
        """Send ahead of everything else, also in the quiet hours: a person pressed the button.

        The account's own limits still hold. ``notice`` says what happens now: sending, or until when it waits and why.
        """
        notice = {}

        def write(data):
            settings = {**DEFAULT_SETTINGS, **(data.get("settings") or {})}
            if not settings["enabled"]:
                raise RuntimeError("Phần bình luận đang tắt nên chưa gửi được. Hãy bật công tắc ở đầu tab rồi bấm Gửi ngay.")
            task = self._task(data, task_id)
            if task["status"] not in {"draft", "pending"}:
                raise RuntimeError("Chỉ gửi ngay được bình luận đang chờ.")
            if not str(task.get("content") or "").strip():
                raise RuntimeError("Bình luận chưa có nội dung.")
            now = self._now()
            later, note = self._wait_reason(data, {**task, "urgent": True}, settings, now)
            task.update(status="pending", urgent=True, scheduled_at=_iso(later or now), error=note, updated_at=_iso(now))
            if later:
                notice["text"] = f"Chưa gửi được ngay: {note} Sẽ tự gửi lúc {_clock(later)}."
            elif note:
                notice["text"] = f"Chưa gửi được ngay: {note}"
            elif self._activity:
                notice["text"] = f"Sẽ gửi ngay khi xong việc đang chạy: {self._activity}."
            else:
                notice["text"] = "Đang gửi."
            return task

        task = self.store.update(write)
        self._wake.set()
        return {**task, "notice": notice["text"]}

    def _wait_reason(self, data: dict, task: dict, settings: dict, now: float) -> tuple[float, str]:
        """(when, why) a pending task has to wait; (0, "") when it may go out now, (0, why) when a person must act first."""
        profile_id, platform, task_id = task["profile_id"], task["platform"], task["id"]
        hold = verification_hold(profile_id, platform)
        if hold:
            return 0, verification_message(hold)
        key = _account_key(profile_id, platform)
        block = data["blocks"].get(key)
        if _block_active(block, now):
            until = _ts(block.get("until"))
            why = str(block.get("message") or "Tài khoản đang bị chặn.").strip()
            return (until, why) if until else (0.0, f"{why} Hãy xử lý rồi bấm Tiếp tục.")
        rest = _ts((data.get("pace") or {}).get(key, {}).get("rest_until"))
        if rest > now:
            return rest, "Tài khoản đang nghỉ giữa hai lượt chạy."
        next_day = self._day_start(now) + 86400 + settings["quiet_end"] * 3600
        if not task.get("urgent") and in_quiet_hours(now, settings["quiet_start"], settings["quiet_end"]):
            return (
                quiet_end_after(now, settings["quiet_start"], settings["quiet_end"]) + self._rng.uniform(60, 900),
                "Giờ nghỉ; sẽ gửi sau.",
            )
        if self._sent_since(data, profile_id, platform, self._day_start(now), task_id) >= settings["account_daily_cap"]:
            return next_day + self._rng.uniform(60, 1800), f"Tài khoản đã đủ {settings['account_daily_cap']} bình luận hôm nay."
        if self._sent_since(data, profile_id, platform, now - 3600, task_id) >= settings["account_hourly_cap"]:
            return now + self._rng.uniform(900, 1800), f"Tài khoản đã đủ {settings['account_hourly_cap']} bình luận trong 1 giờ."
        rule = data["rules"].get(task.get("rule_id") or "")
        if rule is not None:
            done_today = sum(
                1
                for other in data["tasks"].values()
                if other.get("rule_id") == rule["id"]
                and other.get("status") in SENT
                and other.get("id") != task_id
                and _ts(other.get("done_at") or other.get("updated_at")) >= self._day_start(now)
            )
            if done_today >= rule["daily_cap"]:
                return next_day + self._rng.uniform(60, 1800), f"Quy tắc đã đủ {rule['daily_cap']} bình luận hôm nay."
        last, gap = self._last_sent(data, profile_id, platform, task_id), settings["min_gap_seconds"]
        if last and now - last < gap:
            return last + gap * self._rng.uniform(1.0, 1.4), f"Cần cách bình luận trước ít nhất {gap} giây."
        return 0.0, ""

    def delete_tasks(self, task_ids: list[str]) -> int:
        def write(data):
            count = 0
            for task_id in task_ids:
                task = data["tasks"].get(task_id)
                if task and task["status"] in TERMINAL | {"draft"}:
                    data["tasks"].pop(task_id)
                    count += 1
            return count

        return self.store.update(write)

    def clear_finished(self) -> int:
        def write(data):
            drop = [tid for tid, task in data["tasks"].items() if task.get("status") in {"done", "canceled"}]
            for tid in drop:
                data["tasks"].pop(tid)
            return len(drop)

        return self.store.update(write)

    def resume_account(self, profile_id: str, platform: str) -> None:
        key = _account_key(str(profile_id), str(platform))

        def write(data):
            data["blocks"].pop(key, None)
            data["accounts"].pop(key, None)
            data["pace"].pop(key, None)
            now = _iso(self._now())
            for rule in data["rules"].values():
                if _account_key(rule["profile_id"], rule["platform"]) == key and rule.get("paused_reason"):
                    rule.update(paused_reason="", failures=0, next_run_at=now)

        self.store.update(write)
        clear_account_issue(profile_id, platform, areas=("comments",))
        self._wake.set()

    def account_verified(self, profile_id: str, platform: str) -> None:
        key = _account_key(profile_id, platform)

        def write(data):
            block = data["blocks"].get(key) or {}
            if block.get("kind") in {"captcha", "verification", "login", "restricted"}:
                data["blocks"].pop(key, None)

        self.store.update(write)
        self._wake.set()

    # -- overview -------------------------------------------------------------------------------------------------
    def overview(self, limit: int = 400) -> dict[str, Any]:
        data = self.store.read(lambda data: data)
        settings = {**DEFAULT_SETTINGS, **{k: v for k, v in (data.get("settings") or {}).items() if k in DEFAULT_SETTINGS}}
        now = self._now()
        order = {"sending": 0, "uncertain": 1, "draft": 2, "pending": 3, "failed": 4, "done": 5, "canceled": 6}
        tasks = sorted(
            data["tasks"].values(),
            key=lambda task: (order.get(task.get("status"), 9), -_ts(task.get("updated_at"))),
        )
        counts: dict[str, int] = {status: 0 for status in TASK_STATUSES}
        for task in data["tasks"].values():
            counts[task.get("status", "")] = counts.get(task.get("status", ""), 0) + 1
        accounts = []
        keys = {_account_key(r["profile_id"], r["platform"]) for r in data["rules"].values()}
        keys |= {_account_key(t["profile_id"], t["platform"]) for t in data["tasks"].values()}
        keys |= set(data["blocks"])
        for key in sorted(keys):
            block = data["blocks"].get(key)
            profile_id, platform = key.split(":", 1)
            accounts.append(
                {
                    "key": key,
                    "profile_id": profile_id,
                    "profile_name": self._profile_name(profile_id),
                    "platform": platform,
                    "sent_today": self._sent_since(data, profile_id, platform, self._day_start(now)),
                    "sent_hour": self._sent_since(data, profile_id, platform, now - 3600),
                    "block": block if _block_active(block, now) else None,
                    "rest_until": (data["pace"].get(key) or {}).get("rest_until", "")
                    if _ts((data["pace"].get(key) or {}).get("rest_until")) > now
                    else "",
                    "risk_level": int((data["risk"].get(key) or {}).get("level") or 0),
                    "handle": (data["accounts"].get(key) or {}).get("handle", ""),
                }
            )
        return {
            "rules": sorted(map(self._current, data["rules"].values()), key=lambda rule: rule.get("created_at") or ""),
            "tasks": tasks[:limit],
            "total_tasks": len(tasks),
            "counts": counts,
            "accounts": accounts,
            "settings": settings,
            "quiet_now": in_quiet_hours(now, settings["quiet_start"], settings["quiet_end"]),
            "activity": self._activity,
            "attention": self._attention,
            "worker_running": bool(self._thread and self._thread.is_alive()),
            "styles": [{"id": style.id, "name": style.name} for style in comment_ai.STYLES],
            "max_length": MAX_LENGTH,
        }

    # -- counting -------------------------------------------------------------------------------------------------
    @staticmethod
    def _day_start(ts: float) -> float:
        return datetime.fromtimestamp(ts).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    @staticmethod
    def _sent_since(data: dict, profile_id: str, platform: str, since: float, exclude: str = "") -> int:
        return sum(
            1
            for task in data["tasks"].values()
            if task.get("profile_id") == profile_id
            and task.get("platform") == platform
            and task.get("status") in SENT
            and task.get("id") != exclude
            and _ts(task.get("done_at") or task.get("updated_at")) >= since
        )

    @staticmethod
    def _last_sent(data: dict, profile_id: str, platform: str, exclude: str = "") -> float:
        stamps = [
            _ts(task.get("done_at") or task.get("updated_at"))
            for task in data["tasks"].values()
            if task.get("profile_id") == profile_id
            and task.get("platform") == platform
            and task.get("status") in SENT
            and task.get("id") != exclude
        ]
        return max(stamps, default=0.0)

    def _rule_used_today(self, data: dict, rule_id: str) -> int:
        start = self._day_start(self._now())
        return sum(
            1
            for task in data["tasks"].values()
            if task.get("rule_id") == rule_id and task.get("status") in RESERVED and _ts(task.get("created_at")) >= start
        )

    def _schedule_times(self, data: dict, profile_id: str, platform: str, count: int) -> list[float]:
        """Send times for ``count`` new tasks of one account, after the ones already waiting."""
        settings = {**DEFAULT_SETTINGS, **(data.get("settings") or {})}
        gap = float(settings["min_gap_seconds"])
        waiting = [
            _ts(task.get("scheduled_at"))
            for task in data["tasks"].values()
            if task.get("profile_id") == profile_id and task.get("platform") == platform and task.get("status") == "pending"
        ]
        now = self._now()
        start = max([now + self._rng.uniform(15, 45)] + [stamp + gap * self._rng.uniform(1.0, 1.6) for stamp in waiting])
        last = self._last_sent(data, profile_id, platform)
        if last:
            start = max(start, last + gap)
        times = []
        when = start
        rest_every = self._rng.randint(3, 6)
        for index in range(count):
            if index:
                when += gap * self._rng.uniform(1.0, 1.6)
                if index % rest_every == 0:
                    when += self._rng.uniform(180, 480)  # a longer break now and then, like a person
            times.append(when)
        return times

    # -- worker ---------------------------------------------------------------------------------------------------
    def start_scheduler(self) -> bool:
        with self._thread_lock:
            if self._thread and self._thread.is_alive():
                return False
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="comment-worker")
            self._thread.start()
            return True

    def stop_scheduler(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout)

    def _loop(self) -> None:
        self.recover()
        while not self._stop.is_set():
            worked = False
            try:
                worked = self.tick()
            except Exception:  # noqa: BLE001 - one bad task must not stop the worker
                logger.exception("[Bình luận] Lỗi không lường trước trong vòng xử lý")
            if not worked:
                self._wake.wait(TICK_SECONDS)
                self._wake.clear()

    def recover(self) -> int:
        """After a restart: a task cut off while sending is uncertain if its send click happened, else pending."""

        def write(data):
            count = 0
            now = _iso(self._now())
            for task in data["tasks"].values():
                if task.get("status") == "sending":
                    if task.get("submitted"):
                        task.update(status="uncertain", done_at=now, error="Relay dừng lúc đang gửi; hãy kiểm tra trên bài.")
                    else:
                        task.update(status="pending", scheduled_at=now)
                    task["updated_at"] = now
                    count += 1
            return count

        self._recovered = True
        return self.store.update(write)

    def tick(self) -> bool:
        """Do one unit of work (one rule run or one send). Returns whether there was any."""
        if not self._recovered:
            self.recover()
        with self._thread_lock:
            requested = self._run_requests.pop(0) if self._run_requests else ""
        if requested:
            self._safe_run_rule(requested)
            return True
        data = self.store.read(lambda data: data)
        settings = {**DEFAULT_SETTINGS, **(data.get("settings") or {})}
        if not settings["enabled"]:
            return False
        now = self._now()
        due_tasks = sorted(
            (
                task
                for task in data["tasks"].values()
                if task.get("status") == "pending"
                and _ts(task.get("scheduled_at")) <= now
                and not _held(data, _account_key(task["profile_id"], task["platform"]), now)
                and not verification_hold(task["profile_id"], task["platform"])
            ),
            key=lambda task: (not task.get("urgent"), _ts(task.get("scheduled_at"))),
        )
        if due_tasks and due_tasks[0].get("urgent"):  # "Gửi ngay" goes before everything else, quiet hours included
            self.execute(due_tasks[0]["id"])
            return True
        due_rules = sorted(
            (
                rule
                for rule in data["rules"].values()
                if rule.get("enabled")
                and not rule.get("paused_reason")
                and not _held(data, _account_key(rule["profile_id"], rule["platform"]), now)
                and not verification_hold(rule["profile_id"], rule["platform"])
                and _ts(rule.get("next_run_at")) <= now
            ),
            key=lambda rule: _ts(rule.get("next_run_at")),
        )
        if due_rules:
            self._safe_run_rule(due_rules[0]["id"])
            return True
        if in_quiet_hours(now, settings["quiet_start"], settings["quiet_end"]):
            return False
        if due_tasks:
            self.execute(due_tasks[0]["id"])
            return True
        return False

    def _safe_run_rule(self, rule_id: str) -> None:
        try:
            self.run_rule(rule_id)
        except LookupError:
            pass
        except Exception:  # noqa: BLE001 - reported on the rule by run_rule itself
            logger.exception("[Bình luận] Quy tắc %s lỗi", rule_id)

    # -- running a rule -------------------------------------------------------------------------------------------
    def _rule(self, rule_id: str) -> dict:
        rule = self.store.read(lambda data: data["rules"].get(rule_id))
        if rule is None:
            raise LookupError("Không tìm thấy quy tắc.")
        return self._current(rule)

    @staticmethod
    def _current(rule: dict) -> dict:
        """A stored rule with its voices and language as they are kept now (older versions stored them differently)."""
        voices, language = comment_ai.split_voices(
            rule.get("ai_styles") or [rule.get("ai_style") or ""], str(rule.get("language") or "")
        )
        return {**rule, "ai_style": voices[0], "ai_styles": voices, "language": language}

    def _own_account(self, data_accounts: dict, rule: dict) -> dict | None:
        cached = data_accounts.get(_account_key(rule["profile_id"], rule["platform"]))
        if cached and self._now() - float(cached.get("checked") or 0) < ACCOUNT_CACHE_SECONDS:
            return cached
        return None

    @staticmethod
    def _taken(data: dict) -> set[str]:
        """What this and every other rule already handled (a canceled task may be done again)."""
        return {dedup_key(task) for task in data["tasks"].values() if task.get("status") != "canceled"}

    def _left_today(self, data: dict, rule: dict, dry_run: bool) -> int:
        return max(0, rule["daily_cap"] - (0 if dry_run else self._rule_used_today(data, rule["id"])))

    def _discover(self, rule: dict, *, dry_run: bool = False) -> tuple[dict, list[dict], dict[str, Any]]:
        """(own account, raw finds, notes) from the browser: finds are {"post": {...}, "comment": {...} | None}.

        For an AI comment on a post, the find also gets ``thread``: the comments already under it. Only the posts that
        will be commented on are opened for that, one page load each. A preview (``dry_run``) reads every post, also
        those whose comment count did not move.

        Notes: ``counts`` (post id -> comment count of each post read), ``unchanged`` (posts not opened because their
        count did not move) and ``loads`` (pages opened, for pacing).
        """
        key = _account_key(rule["profile_id"], rule["platform"])
        cached, seen, taken, left = self.store.read(
            lambda data: (
                self._own_account(data["accounts"], rule),
                dict(data["seen"].get(key) or {}),
                self._taken(data),
                self._left_today(data, rule, dry_run),
            )
        )
        room = min(rule["max_per_run"], left)
        compose_ai = rule["compose"] in {"ai", "ai_fallback"}
        read_context = compose_ai and rule.get("read_context", True)
        notes: dict[str, Any] = {"counts": {}, "unchanged": 0, "loads": 0}

        def unchanged(post: Post) -> bool:
            last = seen.get(post.id) if post.id else None
            return bool(
                not dry_run
                and last
                and post.comments >= 0
                and int(last.get("comments", -2)) == post.comments
                and self._now() - float(last.get("at") or 0) < RECHECK_UNCHANGED_SECONDS
            )

        async def operation(adapter, page):
            own = cached
            if own is None:
                account = await adapter.own_account(page)
                notes["loads"] += 1
                own = {"profile_url": account.profile_url, "handle": account.handle, "name": account.name, "checked": self._now()}
            if rule["mode"] == "auto_reply" and rule["target"] == "own_posts":
                gathered = await self._read_all_comments(adapter, page, own, rule, notes)
                if gathered is not None:
                    return own, gathered
            if rule["target"] == "own_posts":
                if notes["loads"]:
                    await self._read_pause(0)
                posts = await adapter.list_posts(page, own["profile_url"], limit=rule["recent_posts"])
                notes["loads"] += 1
            elif rule["target"] == "keyword":
                posts = []
                for index, keyword in enumerate(rule["keywords"][:MAX_SEARCH_KEYWORDS]):
                    if index:
                        await self._read_pause(index)
                    for post in await adapter.search_posts(page, keyword, limit=10):
                        if all(other.url != post.url for other in posts):
                            posts.append(post)
                    notes["loads"] += 1
            else:
                posts = [Post(url=url) for url in rule["post_urls"]]
            finds: list[dict] = []
            if rule["mode"] == "auto_reply":
                read_posts = posts[: max(rule["recent_posts"], len(rule["post_urls"]))]
                failures: list[Exception] = []
                reads = 0
                for post in read_posts:
                    if unchanged(post):
                        notes["unchanged"] += 1
                        continue
                    if reads or notes["loads"]:
                        await self._read_pause(reads)
                    reads += 1
                    notes["loads"] += 1
                    try:
                        comments = await adapter.read_comments(page, post.url, limit=40, own_handle=own.get("handle", ""))
                    except CommentUnavailable as exc:
                        logger.info("[Bình luận] Bỏ qua %s: %s", post.url, exc)
                        continue
                    except CommentBlocked:
                        raise  # the account itself is stuck: stop and tell the person
                    except Exception as exc:  # noqa: BLE001 - one post that will not open must not sink the whole run
                        logger.warning("[Bình luận] Không đọc được %s: %s", post.url, exc)
                        failures.append(exc)
                        continue
                    if post.id and post.comments >= 0:
                        notes["counts"][post.id] = post.comments
                    if compose_ai and not post.text:
                        post.text = await self._open_post_text(adapter, page)
                    for comment in comments:
                        finds.append({"post": post.to_dict(), "comment": comment.to_dict()})
                if failures and len(failures) == reads:
                    raise failures[0]
            else:
                for post in posts:
                    finds.append({"post": post.to_dict(), "comment": None})
                if compose_ai:
                    # The AI writes better with the post's own words; read them for the few that will be used.
                    fresh = [find for find in finds if dedup_key(self._probe(rule, find)) not in taken]
                    for find in fresh[: room * 2]:
                        if not find["post"].get("text"):
                            await self._read_post(adapter, page, find, own, notes, comments=read_context)
                if read_context:
                    for find in self.select(rule, own, finds, taken, room)[0]:
                        if "thread" not in find:
                            await self._read_post(adapter, page, find, own, notes, comments=True)
            return own, finds

        if rule["mode"] == "auto_reply":
            pages = 2 + max(rule["recent_posts"], len(rule["post_urls"]))
        else:
            pages = 2 + rule["max_per_run"] * (3 if read_context else 2)
        own, finds = self._run_browser(rule["profile_id"], rule["platform"], operation, pages=pages)
        return own, finds, notes

    @staticmethod
    def _probe(rule: dict, find: dict) -> dict:
        """The task this find would become, as far as ``dedup_key`` is concerned."""
        post = find["post"]
        return {
            "profile_id": rule["profile_id"],
            "platform": rule["platform"],
            "post_key": post.get("id") or post.get("url"),
            "post_url": post.get("url"),
            "target_comment": find.get("comment"),
        }

    async def _read_post(self, adapter, page, find: dict, own: dict, notes: dict, *, comments: bool) -> None:
        """Open one post and keep on ``find`` what the AI needs: its text when unknown, and the comments under it.

        Both come from the same page load. A post that will not show them is still usable, so only a blocked account
        stops the run.
        """
        post = find["post"]
        if notes["loads"]:
            await self._read_pause(notes.get("posts_read", 0))
        notes["posts_read"] = notes.get("posts_read", 0) + 1
        notes["loads"] += 1
        opened = False
        if comments:
            find["thread"] = []
            try:
                rows = await adapter.read_comments(page, post["url"], limit=THREAD_READ, own_handle=own.get("handle", ""))
                find["thread"] = [row.to_dict() for row in rows]
                opened = True
            except CommentBlocked:
                raise
            except Exception as exc:  # noqa: BLE001 - comments off, or the page changed
                logger.info("[Bình luận] Không đọc được bình luận dưới %s: %s", post["url"], exc)
        if post.get("text"):
            return
        if opened:
            post["text"] = await self._open_post_text(adapter, page)
            return
        try:
            post["text"] = await adapter.describe_post(page, post["url"])
        except CommentBlocked:
            raise
        except Exception:  # noqa: BLE001 - a post without description is still usable
            pass

    @staticmethod
    async def _open_post_text(adapter, page) -> str:
        try:
            return await adapter.open_post_text(page)
        except Exception:  # noqa: BLE001 - only context for the AI
            return ""

    async def _read_all_comments(self, adapter, page, own: dict, rule: dict, notes: dict) -> list[dict] | None:
        """Finds from the platform's one-page list of comments (TikTok Studio), or None to read post by post.

        Only the comments of the ``recent_posts`` newest videos that have comments count.
        """
        reader = getattr(adapter, "read_all_comments", None)
        if reader is None:
            return None
        try:
            rows = await reader(page, own.get("handle", ""), limit=200)
        except NotSupported as exc:
            logger.info("[Bình luận] Đọc từng bài vì: %s", exc)
            return None
        except CommentBlocked:
            raise
        except Exception as exc:  # noqa: BLE001 - the page changed or timed out: the old way still works
            logger.warning("[Bình luận] Trang gom bình luận lỗi, đọc từng bài: %s", exc)
            notes["loads"] += 1
            return None
        notes["loads"] += 1
        notes["one_page"] = True
        newest: dict[str, int] = {}
        for post, _comment in rows:
            newest.setdefault(post.id, post.created_at)
        keep = set(sorted(newest, key=lambda pid: newest[pid], reverse=True)[: rule["recent_posts"]])
        return [{"post": post.to_dict(), "comment": comment.to_dict()} for post, comment in rows if post.id in keep]

    async def _read_pause(self, done: int) -> None:
        """A person does not open post after post without a break: a short pause, and a longer one now and then."""
        low, high = self.read_gap
        if done and done % READ_REST_EVERY == 0:
            low, high = self.read_rest
        if high > 0:
            await asyncio.sleep(self._rng.uniform(low, high))

    def select(self, rule: dict, own: dict, finds: list[dict], taken: set[str], limit: int) -> tuple[list[dict], dict[str, int]]:
        """The finds a rule acts on, and why the others were skipped (pure: no browser, no store)."""
        skipped: dict[str, int] = {}
        chosen: list[dict] = []
        own_handle = str(own.get("handle") or "").lstrip("@").casefold()
        now = self._now()
        seen: set[str] = set()

        def skip(reason: str) -> None:
            skipped[reason] = skipped.get(reason, 0) + 1

        for find in finds:
            post, comment = find["post"], find.get("comment")
            key = dedup_key(self._probe(rule, find))
            if key in taken or key in seen:
                skip("đã làm")
                continue
            if comment is not None:
                author = str(comment.get("author_id") or "").lstrip("@").casefold()
                if comment.get("mine") or (own_handle and author == own_handle):
                    skip("của chính mình")
                    continue
                if rule["scope"] == "top_only" and comment.get("is_reply"):
                    skip("phạm vi")
                    continue
                if rule["scope"] == "reply_only" and not comment.get("is_reply"):
                    skip("phạm vi")
                    continue
                text = str(comment.get("text") or "")
                created = int(comment.get("created_at") or 0)
            else:
                author = str(post.get("author") or "").lstrip("@").casefold()
                if rule["target"] != "own_posts" and own_handle and author == own_handle:
                    skip("của chính mình")
                    continue
                text = str(post.get("text") or "")
                created = int(post.get("created_at") or 0)
            if len(text.strip()) < rule["min_length"]:
                skip("quá ngắn")
                continue
            if rule["max_age_hours"] and created and now - created > rule["max_age_hours"] * 3600:
                skip("quá cũ")
                continue
            matched, reason = keywords_match(text, rule["match_mode"], rule["include"], rule["exclude"])
            if not matched:
                skip("có từ loại trừ" if reason == "excluded" else "không khớp bộ lọc")
                continue
            if len(chosen) >= limit:
                skip("vượt giới hạn")
                find["capped"] = True
                continue
            seen.add(key)
            chosen.append(find)
        return chosen, skipped

    def compose(self, rule: dict, find: dict, recent: list[str], ai_state: dict) -> tuple[str, str, str]:
        """(content, source, ai error) for one find. Empty content: a person has to write it.

        The AI also gets the other comments under the post (``find["thread"]``). The voice it wrote in is left in
        ``find["voice"]``.
        """
        post, comment = find["post"], find.get("comment") or {}
        thread = find.get("thread") or []
        context = {
            "nick": comment.get("author") or comment.get("author_id") or "",
            "author": post.get("author") or "",
            "kw": (rule["keywords"] or rule["include"] or [""])[0],
            "post": str(post.get("text") or "")[:40],
        }
        ai_error = ""
        if rule["compose"] in {"ai", "ai_fallback"} and not ai_state.get("broken"):
            voice = self._next_voice(rule, ai_state)
            try:
                for _ in range(2):
                    raw = self._ai(
                        platform=rule["platform"],
                        mode=rule["mode"],
                        style_id=voice,
                        max_chars=rule["max_chars"] or 0,
                        post_text=str(post.get("text") or ""),
                        comment_text=str(comment.get("text") or ""),
                        comment_author=str(context["nick"]),
                        extra=rule["ai_extra"],
                        recent=recent,
                        thread=thread,
                        language=rule["language"],
                    )
                    text = finalize_comment(raw, rule["platform"], max_chars=rule["max_chars"], allow_links=rule["allow_links"])
                    ai_state["failures"] = 0
                    if not comment_ai.is_copy(text, thread):
                        find["voice"] = voice
                        return text, "ai", ""
                    recent = [*recent, text]  # ask once more, naming the sentence to stay away from
                ai_error = "AI chỉ chép lại bình luận đã có dưới bài."
            except comment_ai.AiCommentError as exc:
                ai_error = str(exc)
                ai_state["failures"] = ai_state.get("failures", 0) + 1
                if exc.fatal or ai_state["failures"] >= 2:
                    ai_state["broken"] = ai_error  # stop asking for the rest of this run
            except CommentTextError as exc:
                ai_error = f"AI trả về nội dung không dùng được: {exc}"
            except Exception as exc:  # noqa: BLE001 - a broken AI answer falls back like any other failure
                ai_error = f"AI lỗi: {exc}"
                ai_state["failures"] = ai_state.get("failures", 0) + 1
        elif ai_state.get("broken"):
            ai_error = ai_state["broken"]
        if rule["compose"] in {"template", "ai_fallback"} and rule["templates"]:
            try:
                text = finalize_comment(
                    pick_template(rule["templates"], context, self._rng, avoid=recent),
                    rule["platform"],
                    max_chars=rule["max_chars"],
                    allow_links=rule["allow_links"],
                )
                return text, ("template" if rule["compose"] == "template" else "ai_fallback"), ai_error
            except CommentTextError as exc:
                return "", "template", str(exc)
        return "", "ai_empty", ai_error or "Không có mẫu câu dự phòng."

    def _next_voice(self, rule: dict, ai_state: dict) -> str:
        """The voice of the next comment: the rule's voices in random order, all used before one comes back."""
        left = ai_state.setdefault("voices", [])
        if not left:
            left.extend(rule["ai_styles"])
            self._rng.shuffle(left)
        return left.pop()

    @staticmethod
    def _add_threads(rule: dict, chosen: list[dict], finds: list[dict]) -> None:
        """Turn each chosen find's ``thread`` into the texts the AI reads: other people's comments on the same post.

        A reply rule already read every comment of the post, so nothing more is opened for it.
        """
        if rule["compose"] == "template" or not rule.get("read_context", True):
            return
        by_post: dict[str, list[dict]] = {}
        if rule["mode"] == "auto_reply":
            for find in finds:
                by_post.setdefault(_post_key(rule["platform"], find["post"]), []).append(find["comment"])
        for find in chosen:
            rows = by_post.get(_post_key(rule["platform"], find["post"]), []) if find.get("comment") else find.get("thread") or []
            target = (find.get("comment") or {}).get("id")
            find["thread"] = comment_ai.thread_lines(
                str(row.get("text") or "") for row in rows if not row.get("mine") and row.get("id") != target
            )

    def run_rule(self, rule_id: str, *, dry_run: bool = False, rule_override: dict | None = None) -> dict[str, Any]:
        """Find, filter and compose. ``dry_run`` returns the would-be comments and saves nothing."""
        rule = rule_override or self._rule(rule_id)
        started = self._now()
        self._activity = f"Đang chạy quy tắc \"{rule['name']}\""
        try:
            try:
                own, finds, notes = self._discover(rule, dry_run=dry_run)
            except (ProfileBusy, AccountVerificationRequired) as exc:
                if not dry_run:
                    self._finish_rule(rule["id"], error=str(exc), next_in=BUSY_RETRY_SECONDS)
                raise
            except CommentBlocked as exc:
                if not dry_run:
                    block = self._block(rule["profile_id"], rule["platform"], exc)
                    self._finish_rule(rule["id"], error=block["message"], next_in=None)
                raise
            except (NotSupported, CommentUnavailable, ValueError) as exc:
                if not dry_run:
                    self._finish_rule(rule["id"], error=str(exc), next_in=rule["interval_minutes"] * 60)
                raise
            except Exception as exc:
                if not dry_run:
                    self._finish_rule(rule["id"], error=f"Không đọc được {PLATFORM_LABELS[rule['platform']]}: {exc}", next_in=rule["interval_minutes"] * 60, failed=True)
                raise
            if not dry_run:
                self._after_browser(rule["profile_id"], rule["platform"], loads=notes["loads"])

            data = self.store.read(lambda data: data)
            remaining = self._left_today(data, rule, dry_run)
            chosen, skipped = self.select(rule, own, finds, self._taken(data), min(rule["max_per_run"], remaining))
            self._add_threads(rule, chosen, finds)
            recent = [
                task["content"]
                for task in sorted(data["tasks"].values(), key=lambda task: task.get("created_at") or "")
                if task.get("rule_id") == rule["id"] and task.get("content")
            ][-5:]
            ai_state: dict[str, Any] = {}
            composed = []
            for find in chosen:
                content, source, ai_error = self.compose(rule, find, recent, ai_state)
                if content:
                    recent.append(content)
                composed.append((find, content, source, ai_error))

            summary = self._summary(len(finds), len(composed), skipped, remaining == 0, notes["unchanged"])
            if dry_run:
                return {
                    "own": {key: own.get(key) for key in ("handle", "name", "profile_url")},
                    "found": len(finds),
                    "skipped": skipped,
                    "summary": summary,
                    "items": [
                        {
                            "post": find["post"],
                            "comment": find.get("comment"),
                            "content": content,
                            "source": source,
                            "ai_error": ai_error,
                            "voice": find.get("voice", ""),
                            "thread": find.get("thread") or [],
                        }
                        for find, content, source, ai_error in composed
                    ],
                }

            # A post whose comments were left for later (limit reached) must be read again next time.
            capped = {str(find["post"].get("id")) for find in finds if find.get("capped")}
            counts = {pid: count for pid, count in notes["counts"].items() if pid not in capped}

            def write(store_data):
                key = _account_key(rule["profile_id"], rule["platform"])
                store_data["accounts"][key] = own
                if counts:
                    seen = store_data["seen"].setdefault(key, {})
                    for pid, count in counts.items():
                        seen[pid] = {"comments": count, "at": self._now()}
                    if len(seen) > SEEN_POSTS_KEPT:
                        for pid in sorted(seen, key=lambda pid: seen[pid]["at"])[: len(seen) - SEEN_POSTS_KEPT]:
                            seen.pop(pid)
                live = store_data["rules"].get(rule["id"])
                if live is None:
                    return []
                fresh_taken = self._taken(store_data)
                created = []
                for find, content, source, ai_error in composed:
                    review = live.get("require_review", True) or not content
                    target = find.get("comment")
                    task = self._new_task(
                        rule_id=rule["id"],
                        profile_id=rule["profile_id"],
                        platform=rule["platform"],
                        post=find["post"],
                        target=({**target, "post_url": find["post"]["url"]} if target else None),
                        content=content,
                        source=source,
                        status="draft" if review else "pending",
                        scheduled_at=self._now(),
                        ai_error=ai_error,
                        voice=find.get("voice", ""),
                        context_count=len(find.get("thread") or []) if source == "ai" else 0,
                    )
                    if dedup_key(task) in fresh_taken:
                        continue
                    fresh_taken.add(dedup_key(task))
                    created.append(task)
                pending = [task for task in created if task["status"] == "pending"]
                for task, when in zip(pending, self._schedule_times(store_data, rule["profile_id"], rule["platform"], len(pending))):
                    task["scheduled_at"] = _iso(when)
                for task in created:
                    store_data["tasks"][task["id"]] = task
                now = self._now()
                live.update(
                    last_run_at=_iso(now),
                    next_run_at=_iso(now + live["interval_minutes"] * 60 * self._rng.uniform(0.9, 1.15)),
                    last_result=summary,
                    last_error="",
                    failures=0 if not ai_state.get("broken") else live.get("failures", 0),
                )
                if ai_state.get("broken"):
                    live["last_error"] = f"AI lỗi: {ai_state['broken']}"
                return created

            created = self.store.update(write)
            logger.info(
                "[Bình luận] Quy tắc \"%s\": %s (%.0fs)", rule["name"], summary, self._now() - started
            )
            self._wake.set()
            return {"created": len(created), "summary": summary}
        finally:
            self._activity = ""

    @staticmethod
    def _summary(found: int, made: int, skipped: dict[str, int], capped: bool, unchanged: int = 0) -> str:
        parts = [f"tìm thấy {found}", f"tạo {made}"]
        if unchanged:
            parts.append(f"{unchanged} bài chưa có bình luận mới, không mở")
        if skipped:
            parts.append("bỏ qua: " + ", ".join(f"{reason} {count}" for reason, count in skipped.items()))
        if capped:
            parts.append("đã đủ giới hạn hôm nay")
        return "; ".join(parts)

    def _finish_rule(self, rule_id: str, *, error: str, next_in: float | None, failed: bool = False) -> None:
        def write(data):
            rule = data["rules"].get(rule_id)
            if rule is None:
                return
            now = self._now()
            rule.update(last_run_at=_iso(now), last_error=error)
            if next_in is not None:
                rule["next_run_at"] = _iso(now + next_in)
            if failed:
                rule["failures"] = int(rule.get("failures") or 0) + 1
                if rule["failures"] >= MAX_RULE_FAILURES:
                    rule["paused_reason"] = f"Tạm dừng sau {MAX_RULE_FAILURES} lần lỗi liên tiếp: {error}"

        self.store.update(write)

    def _block(self, profile_id: str, platform: str, exc: CommentBlocked) -> dict[str, Any]:
        """Stop the account. A CAPTCHA or check rests it for longer each time; a sign-in or a lock waits for a person."""
        key = _account_key(profile_id, platform)
        label = PLATFORM_LABELS.get(platform, platform)
        network = self._network_key(profile_id)
        others = self._account_networks(exclude=key) if exc.kind in COOLDOWN_KINDS else {}
        logger.warning("[Bình luận] Dừng %s của hồ sơ %s: %s", label, profile_id, exc)

        def write(data):
            now = self._now()
            block: dict[str, Any] = {"kind": exc.kind, "message": str(exc), "at": _iso(now), "until": ""}
            if exc.kind in COOLDOWN_KINDS:
                risk = data["risk"].setdefault(key, {"level": 0, "calm": 0})
                step = COOLDOWN_STEPS[min(int(risk.get("level") or 0), len(COOLDOWN_STEPS) - 1)]
                risk.update(level=int(risk.get("level") or 0) + 1, calm=0)
                block.update(
                    until=_iso(now + step),
                    level=risk["level"],
                    message=f"{exc} Relay cho tài khoản nghỉ đến {_clock(now + step)} rồi tự thử lại.",
                )
                events = [e for e in data["network"] if now - float(e.get("at") or 0) < NETWORK_WINDOW_SECONDS and e.get("key") != key]
                events.append({"key": key, "network": network, "at": now})
                data["network"] = events
                hit = {e["key"] for e in events if e.get("network") == network}
                if network and len(hit) >= NETWORK_ACCOUNTS:
                    rest = now + NETWORK_COOLDOWN_SECONDS
                    for other, other_network in others.items():
                        current = data["blocks"].get(other)
                        if other_network != network or (_block_active(current, now) and (not current.get("until") or _ts(current["until"]) >= rest)):
                            continue
                        data["blocks"][other] = {
                            "kind": "network",
                            "message": f"{len(hit)} tài khoản dùng chung mạng này vừa gặp CAPTCHA; Relay cho cả mạng nghỉ đến {_clock(rest)}.",
                            "at": _iso(now),
                            "until": _iso(rest),
                        }
            data["blocks"][key] = block
            return block

        block = self.store.update(write)
        what = {"captcha": "gặp CAPTCHA", "verification": "cần xác minh", "login": "hết phiên đăng nhập", "restricted": "bị giới hạn"}
        self._tell(f"{label} · {self._profile_name(profile_id)}: {what.get(exc.kind, 'bị dừng')}", block["message"])
        # Listed with the other account problems; the notice above already told the person.
        report_account_issue(
            profile_id,
            platform,
            "comments",
            block["message"],
            kind={"restricted": "restricted", "captcha": "captcha", "verification": "verification"}.get(exc.kind, "login"),
            notify=False,
        )
        return block

    def _after_browser(self, profile_id: str, platform: str, *, loads: int) -> None:
        """Count the work of a finished browser run: a long stretch earns a rest, calm runs undo past CAPTCHAs."""
        key = _account_key(profile_id, platform)

        def write(data):
            now = self._now()
            pace = data["pace"].setdefault(key, {"count": 0, "last": 0.0, "rest_until": ""})
            if now - float(pace.get("last") or 0) > SESSION_IDLE_SECONDS:
                pace["count"] = 0
            pace["count"] = int(pace.get("count") or 0) + max(1, loads)
            pace["last"] = now
            if pace["count"] >= SESSION_OPERATIONS:
                pace.update(count=0, rest_until=_iso(now + self._rng.uniform(*SESSION_REST_SECONDS)))
            risk = data["risk"].get(key)
            if risk:
                risk["calm"] = int(risk.get("calm") or 0) + 1
                if risk["calm"] >= RECOVERY_RUNS:
                    data["risk"].pop(key, None)
            block = data["blocks"].get(key)
            if block and block.get("until") and not _block_active(block, now):
                data["blocks"].pop(key, None)  # the rest is over and the account worked again

        self.store.update(write)
        clear_account_issue(profile_id, platform, areas=("comments",))

    # -- browser, CAPTCHA and notices -----------------------------------------------------------------------------
    def _run_browser(self, profile_id: str, platform: str, operation, *, pages: int = 2):
        """Run ``operation`` in the profile's browser; a CAPTCHA on the way first asks the person to solve it."""
        require_verified_account(profile_id, platform)
        waiter = self._captcha_waiter(profile_id, platform)

        async def guarded(adapter, page):
            require_verified_account(profile_id, platform)
            token = captcha_waiter.set(waiter)
            try:
                return await operation(adapter, page)
            finally:
                captcha_waiter.reset(token)

        timeout = BROWSER_TIMEOUT_SECONDS + max(0, pages - 4) * 45 + self.captcha_wait_seconds
        return self._browser(profile_id, platform, guarded, timeout=timeout)

    def _captcha_waiter(self, profile_id: str, platform: str):
        async def wait(page) -> bool:
            report_account_issue(profile_id, platform, "comments", "Nền tảng đang yêu cầu xác minh CAPTCHA.",
                                 kind="captcha", notify=False)
            seconds = self.captcha_wait_seconds
            if seconds <= 0 or page is None or not self._window_visible(profile_id):
                return False
            label = PLATFORM_LABELS.get(platform, platform)
            name = self._profile_name(profile_id)
            session, window_id, state = await window_state(page)
            await set_window_state(session, window_id, "normal")
            try:
                await page.bring_to_front()
            except Exception:  # noqa: BLE001 - showing the tab is a courtesy
                pass
            until = self._now() + seconds
            self._attention = {
                "profile_id": profile_id,
                "profile_name": name,
                "platform": platform,
                "until": _iso(until),
                "message": f"{label} đang hiện CAPTCHA ở hồ sơ {name}. Hãy tự giải trong cửa sổ trình duyệt vừa mở trước {_clock(until)}; Relay sẽ chạy tiếp.",
            }
            self._tell(f"{label} · {name}: cần giải CAPTCHA", self._attention["message"])
            logger.warning("[Bình luận] %s hồ sơ %s hiện CAPTCHA; chờ người giải tới %s.", label, profile_id, _clock(until))
            solved = False
            try:
                solved = await wait_until_solved(page, seconds)
            finally:
                self._attention = None
            if solved:
                logger.info("[Bình luận] CAPTCHA của %s hồ sơ %s đã được giải; chạy tiếp.", label, profile_id)
                if state == "minimized":
                    await set_window_state(session, window_id, "minimized")
            return solved

        return wait

    def _window_visible(self, profile_id: str) -> bool:
        """Whether the profile's browser has a window a person can use (a headless one has none)."""
        try:
            from services.browser.browser_profile_service import browser_provider
            from services.browser.local_chromium_config import resolve_local_chromium_config

            profile = self._load_profile(profile_id)
            if browser_provider(profile) != "local_chromium":
                return True
            return not resolve_local_chromium_config(profile).headless
        except Exception:  # noqa: BLE001 - when unsure, offer the wait
            return True

    def _network_key(self, profile_id: str) -> str:
        """Accounts behind the same proxy (or all without one) share a network: TikTok sees them together."""
        try:
            profile = self._load_profile(profile_id)
        except Exception:  # noqa: BLE001
            return ""
        browser = profile.get("browser") or {}
        if str(browser.get("provider") or "local_chromium").casefold() != "local_chromium":
            return ""  # GemLogin keeps its proxies to itself
        proxy = browser.get("proxy") or {}
        server = str(proxy.get("server") or "").strip().casefold() if proxy.get("enabled") else ""
        return f"proxy:{server}" if server else "direct"

    def _account_networks(self, exclude: str) -> dict[str, str]:
        keys = self.store.read(
            lambda data: {_account_key(r["profile_id"], r["platform"]) for r in data["rules"].values()}
            | {_account_key(t["profile_id"], t["platform"]) for t in data["tasks"].values()}
        )
        networks: dict[str, str] = {}
        for key in keys - {exclude}:
            networks[key] = self._network_key(key.split(":", 1)[0])
        return networks

    def _tell(self, title: str, message: str) -> None:
        if self._notify is None:
            return
        try:
            self._notify(title, message)
        except Exception:  # noqa: BLE001 - a notice that fails must not stop the work
            logger.debug("[Bình luận] Không hiện được thông báo", exc_info=True)

    def alerts(self) -> dict[str, Any]:
        """What the top bar shows: a CAPTCHA waiting right now, and accounts stopped or resting."""
        data = self.store.read(lambda data: data)
        now = self._now()
        stopped = []
        for key, block in data["blocks"].items():
            if not _block_active(block, now):
                continue
            profile_id, platform = key.split(":", 1)
            stopped.append(
                {
                    "key": key,
                    "profile_id": profile_id,
                    "profile_name": self._profile_name(profile_id),
                    "platform": platform,
                    "kind": block.get("kind", ""),
                    "until": block.get("until", ""),
                    "message": block.get("message", ""),
                }
            )
        return {"attention": self._attention, "stopped": stopped}

    # -- sending --------------------------------------------------------------------------------------------------
    def execute(self, task_id: str) -> dict[str, Any]:
        """Send one pending task now (limits permitting). Returns the task as it ended."""
        decision: dict[str, Any] = {}

        def claim(data):
            task = data["tasks"].get(task_id)
            if task is None or task.get("status") != "pending":
                decision["skip"] = True
                return task
            settings = {**DEFAULT_SETTINGS, **(data.get("settings") or {})}
            now = self._now()
            hold = verification_hold(task["profile_id"], task["platform"])
            if hold:
                task.update(error=verification_message(hold), updated_at=_iso(now))
                account_activity({"id": task["profile_id"]}, task["platform"], "comments", task_id,
                                 action="deferred", detail=hold["kind"])
                decision["skip"] = True
                return task
            if _held(data, _account_key(task["profile_id"], task["platform"]), now):
                decision["skip"] = True
                return task
            later, note = self._wait_reason(data, task, settings, now)
            if later:
                task.update(scheduled_at=_iso(later), error=note, updated_at=_iso(now))
                decision["skip"] = True
                return task
            if not str(task.get("content") or "").strip():
                task.update(status="draft", error="Chưa có nội dung; hãy viết rồi duyệt.", updated_at=_iso(now))
                decision["skip"] = True
                return task
            task.update(status="sending", submitted=False, attempts=int(task.get("attempts") or 0) + 1, error="", updated_at=_iso(now))
            rule = data["rules"].get(task.get("rule_id") or "")
            decision["allow_links"] = True if rule is None else bool(rule.get("allow_links"))
            decision["max_chars"] = 0 if rule is None else int(rule.get("max_chars") or 0)
            return task

        task = self.store.update(claim)
        if task is None or decision.get("skip"):
            return task or {}

        try:
            content = finalize_comment(
                task["content"], task["platform"], max_chars=decision["max_chars"], allow_links=decision["allow_links"], trim=False
            )
        except CommentTextError as exc:
            return self._finish_task(task_id, "failed", error=str(exc))

        target = task.get("target_comment")
        reply_to = None
        if target:
            reply_to = Comment(
                id=target["id"],
                post_url=target.get("post_url") or task["post_url"],
                text=target.get("text") or "",
                author=target.get("author") or "",
                author_id=target.get("author_id") or "",
                created_at=int(target.get("created_at") or 0),
                is_reply=bool(target.get("is_reply")),
                parent_id=target.get("parent_id") or "",
            )

        def mark_submitted():
            self.store.update(lambda data: data["tasks"].get(task_id, {}).update(submitted=True))

        async def operation(adapter, page):
            account_activity(self._load_profile(task["profile_id"]), task["platform"], "comments", task_id)
            return await adapter.send(page, task["post_url"], content, reply_to=reply_to, on_submit=mark_submitted)

        label = PLATFORM_LABELS.get(task["platform"], task["platform"])
        self._activity = f"Đang gửi {('trả lời' if reply_to else 'bình luận')} {label} (hồ sơ {task['profile_id']})"
        try:
            outcome = self._run_browser(task["profile_id"], task["platform"], operation)
        except ProfileBusy as exc:
            return self._finish_task(task_id, "pending", error=str(exc), later=BUSY_RETRY_SECONDS, uncount=True)
        except AccountVerificationRequired as exc:
            return self._finish_task(task_id, "pending", error=str(exc), later=0, uncount=True)
        except CommentBlocked as exc:
            self._block(task["profile_id"], task["platform"], exc)
            if self._submitted(task_id):
                return self._finish_task(task_id, "uncertain", error=str(exc))
            return self._finish_task(task_id, "pending", error=str(exc), later=0, uncount=True)
        except CommentUnavailable as exc:
            return self._finish_task(task_id, "failed", error=str(exc))
        except Exception as exc:  # noqa: BLE001 - every other error is reported on the task
            message = str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__
            if self._submitted(task_id):
                return self._finish_task(task_id, "uncertain", error=f"Lỗi sau khi bấm gửi: {message}. Hãy kiểm tra trên bài.")
            if int(task.get("attempts") or 0) < 2:
                return self._finish_task(task_id, "pending", error=f"Lỗi, sẽ thử lại: {message}", later=self._rng.uniform(240, 420))
            return self._finish_task(task_id, "failed", error=message, count_failure=True)
        finally:
            self._activity = ""
        self._after_browser(task["profile_id"], task["platform"], loads=2)
        if outcome.status == "ok":
            return self._finish_task(task_id, "done", result={"comment_id": outcome.comment_id, "url": outcome.url})
        if outcome.status == "uncertain":
            return self._finish_task(task_id, "uncertain", error=outcome.error)
        # "failed" is the platform's explicit no (or nothing was sent): the comment does not exist.
        return self._finish_task(task_id, "failed", error=outcome.error, count_failure=True)

    def _submitted(self, task_id: str) -> bool:
        return bool(self.store.read(lambda data: (data["tasks"].get(task_id) or {}).get("submitted")))

    def _finish_task(
        self,
        task_id: str,
        status: str,
        *,
        error: str = "",
        result: dict | None = None,
        later: float | None = None,
        uncount: bool = False,
        count_failure: bool = False,
    ) -> dict[str, Any]:
        def write(data):
            task = data["tasks"].get(task_id)
            if task is None:
                return {}
            now = self._now()
            task.update(status=status, error=error, updated_at=_iso(now))
            if result is not None:
                task["result"] = result
            if status in {"done", "uncertain"}:
                task["done_at"] = _iso(now)
            if status == "pending":
                task["scheduled_at"] = _iso(now + (later or 0))
                task["submitted"] = False
                if uncount:
                    task["attempts"] = max(0, int(task.get("attempts") or 0) - 1)
            rule = data["rules"].get(task.get("rule_id") or "")
            if rule is not None:
                if status == "done":
                    rule["failures"] = 0
                elif count_failure:
                    rule["failures"] = int(rule.get("failures") or 0) + 1
                    if rule["failures"] >= MAX_RULE_FAILURES:
                        rule["paused_reason"] = f"Tạm dừng sau {MAX_RULE_FAILURES} lần gửi lỗi liên tiếp: {error}"
            return task

        task = self.store.update(write)
        if status in {"done", "uncertain", "failed"} and task:
            account_activity({"id": task["profile_id"]}, task["platform"], "comments", task_id, action=status)
        label = PLATFORM_LABELS.get(task.get("platform", ""), task.get("platform", ""))
        if status == "done":
            logger.info("[Bình luận] Đã gửi %s %s (hồ sơ %s)", task.get("kind"), label, task.get("profile_id"))
        elif status in {"failed", "uncertain"}:
            logger.warning("[Bình luận] %s %s (hồ sơ %s): %s", "Lỗi" if status == "failed" else "Chưa chắc", label, task.get("profile_id"), error)
        return task

    # -- direct browser actions from the page ---------------------------------------------------------------------
    def list_posts(self, profile_id: str, platform: str, limit: int = 12) -> dict[str, Any]:
        profile_id = self._check_profile(profile_id)
        if platform not in PLATFORMS:
            raise ValueError("Hãy chọn nền tảng.")

        async def operation(adapter, page):
            account = await adapter.own_account(page)
            posts = await adapter.list_posts(page, account.profile_url, limit=max(1, min(int(limit), 30)))
            return account, posts

        account, posts = self._guarded_browser(profile_id, platform, operation)

        def write(data):
            data["accounts"][_account_key(profile_id, platform)] = {
                "profile_url": account.profile_url,
                "handle": account.handle,
                "name": account.name,
                "checked": self._now(),
            }

        self.store.update(write)
        return {"account": {"handle": account.handle, "name": account.name, "profile_url": account.profile_url}, "posts": [post.to_dict() for post in posts]}

    def read_comments(self, profile_id: str, platform: str, post_url: str) -> dict[str, Any]:
        profile_id = self._check_profile(profile_id)
        if platform not in PLATFORMS:
            raise ValueError("Hãy chọn nền tảng.")
        url = normalize_post_url(platform, post_url)
        key = _account_key(profile_id, platform)
        cached = self.store.read(lambda data: data["accounts"].get(key))
        fresh: dict[str, Any] = {}

        async def operation(adapter, page):
            own = cached
            if not own or self._now() - float(own.get("checked") or 0) >= ACCOUNT_CACHE_SECONDS:
                # Knowing the account marks its own comments, which are not offered for a reply.
                account = await adapter.own_account(page)
                own = {"profile_url": account.profile_url, "handle": account.handle, "name": account.name, "checked": self._now()}
                fresh.update(own)
            rows = await adapter.read_comments(page, url, limit=50, own_handle=own.get("handle", ""))
            return rows, await self._open_post_text(adapter, page)

        comments, post_text = self._guarded_browser(profile_id, platform, operation)
        if fresh:
            self.store.update(lambda data: data["accounts"].__setitem__(key, fresh))
        replied = self.store.read(
            lambda data: {
                (task.get("target_comment") or {}).get("id")
                for task in data["tasks"].values()
                if task.get("profile_id") == profile_id and task.get("platform") == platform and task.get("status") in RESERVED
            }
        )
        return {"post_url": url, "post_text": post_text, "comments": [{**comment.to_dict(), "replied": comment.id in replied} for comment in comments]}

    def _guarded_browser(self, profile_id: str, platform: str, operation):
        try:
            return self._run_browser(profile_id, platform, operation)
        except ProfileBusy as exc:
            raise RuntimeError(str(exc)) from None
        except CommentBlocked as exc:
            self._block(profile_id, platform, exc)
            raise RuntimeError(str(exc)) from None
        except (CommentUnavailable, NotSupported) as exc:
            raise RuntimeError(str(exc)) from None

    def suggest(self, payload: dict[str, Any]) -> dict[str, Any]:
        platform = str(payload.get("platform") or "")
        if platform not in PLATFORMS:
            raise ValueError("Hãy chọn nền tảng.")
        mode = "auto_reply" if payload.get("comment_text") else "auto_comment"
        [voice, *_], language = comment_ai.split_voices([payload.get("style") or ""], str(payload.get("language") or ""))
        try:
            raw = self._ai(
                platform=platform,
                mode=mode,
                style_id=voice,
                max_chars=_clamp(payload.get("max_chars"), 0, 0, 500),
                post_text=str(payload.get("post_text") or "")[:1000],
                comment_text=str(payload.get("comment_text") or "")[:1000],
                comment_author=str(payload.get("comment_author") or "")[:80],
                extra=str(payload.get("extra") or "")[:400],
                recent=[],
                thread=[str(text or "")[:500] for text in payload.get("thread") or []],
                language=language,
            )
            return {"content": finalize_comment(raw, platform, max_chars=_clamp(payload.get("max_chars"), 0, 0, 500))}
        except comment_ai.AiCommentError as exc:
            raise RuntimeError(str(exc)) from None
        except CommentTextError as exc:
            raise RuntimeError(f"AI trả về nội dung không dùng được: {exc}") from None

    def preview_rule(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Run a rule (saved or still being edited) without saving anything: what it would comment, and where."""
        rule_id = str(payload.get("id") or "")
        existing = self.store.read(lambda data: data["rules"].get(rule_id)) if rule_id else None
        rule = self.normalize_rule(payload, existing)
        try:
            return self.run_rule(rule["id"], dry_run=True, rule_override=rule)
        except ProfileBusy as exc:
            raise RuntimeError(str(exc)) from None
        except CommentBlocked as exc:
            self._block(rule["profile_id"], rule["platform"], exc)
            raise RuntimeError(str(exc)) from None
        except (CommentUnavailable, NotSupported) as exc:
            raise RuntimeError(str(exc)) from None
