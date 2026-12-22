"""Keeps a recent picture and the current step of each upload, so whoever started a publish can watch it.

``tracked`` wraps an uploader's ``upload``: it opens the entry and records how it ended. The uploader
calls ``note`` with each step and ``watch`` with its page. The waits it already makes
(``shared_browser_pump.sleep``) then call ``tick``, which saves ``runtime/state/live/<name>.jpg`` only at
important moments: a new step, a warning or error note (a CAPTCHA, for one), and the end (``stop``).
A slow heartbeat covers a page that goes quiet; the step sits beside the picture in ``<name>.json``. While
someone has an upload enlarged (``look``), that one upload gets a picture about every second; the page with every screen (``look_at_all``)
asks for one every two seconds. Each picture
replaces the last, and both files are removed once the upload leaves the view. It works the same with the
browser shown or headless. Pictures are taken on the uploader's own thread, as Playwright requires, and a
failed one is ignored.
"""
from __future__ import annotations

import base64
import functools
import json
import logging
import os
import asyncio
import contextvars
import inspect
import threading
import time
from pathlib import Path

import core.config as config

logger = logging.getLogger(__name__)
MIN_GAP_SECONDS = 1.0     # important moments closer together than this share one picture
HEARTBEAT_SECONDS = 60.0  # safety net: one picture after this long without any; 0 turns it off
WATCHED_GAP_SECONDS = 1.0     # the pace while someone has this upload enlarged
WATCHED_RETRY_SECONDS = 10.0  # that pace after a failed picture, so a stuck page does not hold up the upload
WALL_GAP_SECONDS = 2.0        # the pace of every upload while the page with all the screens is open
LEASE_EXTRA_SECONDS = 2.0     # a pace lasts this much longer than its own gap after the last request for it
RUNNING_STALE_SECONDS = 1800  # a video conversion can run this long without a new step
FINISHED_KEEP_SECONDS = 90
_STARTED_AT = time.time()
_watched_until: dict[tuple[str, float], float] = {}  # (upload name, pace) -> time.monotonic() when it ends
# Windows refuses to replace or delete a file that is open for reading, so readers and writers take turns.
_files_lock = threading.Lock()


class _ContextLocal:
    """Attribute bag kept per thread *and* per asyncio task (a ``ContextVar``, not ``threading.local``).

    Every tracked upload starts with ``reset()`` so tasks created from one parent never share state.
    """

    def __init__(self):
        object.__setattr__(self, "_var", contextvars.ContextVar("live_view_state", default=None))

    def _bag(self) -> dict:
        bag = self._var.get()
        if bag is None:
            bag = {}
            self._var.set(bag)
        return bag

    def reset(self) -> None:
        self._var.set({})

    def __getattr__(self, name):
        try:
            return self._bag()[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name, value):
        self._bag()[name] = value


_local = _ContextLocal()


def live_dir() -> Path:
    return Path(config.BASE_DIR) / "runtime" / "state" / "live"


def tracked(platform: str):
    """Decorator for ``upload(self, video_path, video, profile)``."""

    def decorate(upload):
        if inspect.iscoroutinefunction(upload):
            @functools.wraps(upload)
            async def async_wrapper(self, video_path, video, profile):
                begin(platform, str(profile.get("id", "1")))
                succeeded = False
                error = ""
                try:
                    succeeded = await upload(self, video_path, video, profile)
                    return succeeded
                except Exception as exc:
                    error = str(exc)
                    raise
                finally:
                    finish(bool(succeeded), error=error or str(profile.get("_upload_error") or ""),
                           post_url=str(profile.get("_post_url") or ""))

            return async_wrapper

        @functools.wraps(upload)
        def wrapper(self, video_path, video, profile):
            begin(platform, str(profile.get("id", "1")))
            succeeded = False
            error = ""
            try:
                succeeded = upload(self, video_path, video, profile)
                return succeeded
            except Exception as exc:
                error = str(exc)
                raise
            finally:
                finish(bool(succeeded), error=error or str(profile.get("_upload_error") or ""),
                       post_url=str(profile.get("_post_url") or ""))

        return wrapper

    return decorate


def begin(platform: str, profile_id: str, total_steps: int = 7) -> None:
    _local.reset()
    _local.page = None
    _local.path = live_dir() / f"{platform}_{profile_id}.jpg"
    _local.state = {
        "platform": platform,
        "profile_id": profile_id,
        "step": 0,
        "total_steps": total_steps,
        "message": "",
        "level": "info",
        "status": "running",
    }
    try:
        _local.path.unlink(missing_ok=True)  # the picture of the previous upload
    except OSError:
        pass
    _save_state()


def note(step: int, message: str, args: tuple = (), *, level: str = "info") -> None:
    state = getattr(_local, "state", None)
    if state is None:
        return
    try:
        text = message % args
    except (TypeError, ValueError):
        text = message
    # An important moment: a new step, or anything that is not plain progress (CAPTCHA, warning, error).
    # Repeated "still waiting" notes of the same step are not, so they do not trigger a picture.
    if step != state.get("step") or level != "info":
        _local.pending = True
    state.update(step=step, message=text[:200], level=level)
    _save_state()


def finish(succeeded: bool, *, error: str = "", post_url: str = "", unconfirmed: bool = False) -> None:
    """``unconfirmed``: the post was sent but the platform never said it is up, which is not a failure."""
    state = getattr(_local, "state", None)
    if state is None:
        return
    state["status"] = "done" if succeeded else "unconfirmed" if unconfirmed else "failed"
    if not succeeded and error:
        state.update(error=error, message=error, level="warning" if unconfirmed else "error")
    if (succeeded or unconfirmed) and post_url:
        state["post_url"] = post_url
    _save_state()
    _local.state = None


def watch(page, name: str) -> None:
    _local.page = page
    _local.path = live_dir() / f"{name}.jpg"
    _local.taken_at = 0.0  # nothing taken yet: the first loaded page gets a picture
    _local.retry_gap = 0.0
    # ``pending`` is kept: a note made before the page was watched still wants its picture.


def _is_watched(name: str, gap: float) -> bool:
    return time.monotonic() < _watched_until.get((name, gap), 0.0)


def _watch(names, gap: float) -> None:
    now = time.monotonic()
    for key in [key for key, until in list(_watched_until.items()) if until <= now]:
        _watched_until.pop(key, None)
    for name in names:
        _watched_until[(name, gap)] = now + gap + LEASE_EXTRA_SECONDS


def _due(now: bool) -> bool:
    """Whether a picture should be taken now: forced, an important moment is waiting, someone is looking, or
    the page is silent."""
    if now:
        return True
    elapsed = time.monotonic() - _local.taken_at
    if getattr(_local, "pending", False):
        return elapsed >= MIN_GAP_SECONDS  # several important notes in a burst share one picture
    for gap in (WATCHED_GAP_SECONDS, WALL_GAP_SECONDS):
        if elapsed >= max(gap, _local.retry_gap) and _is_watched(_local.path.stem, gap):
            return True
    return HEARTBEAT_SECONDS > 0 and elapsed >= HEARTBEAT_SECONDS


def tick(*, now: bool = False) -> None:
    page = getattr(_local, "page", None)
    if page is None or not _due(now):
        return
    try:
        if page.url == "about:blank":
            return
        _local.taken_at = time.monotonic()
        _local.retry_gap = WATCHED_RETRY_SECONDS  # until this one succeeds
        image = page.screenshot(type="jpeg", quality=55, scale="css", timeout=4000)
        _replace(_local.path, image)
        _local.pending = False
        _local.retry_gap = 0.0
        _save_state()
    except Exception as exc:  # noqa: BLE001 - a picture must never fail or slow an upload further
        logger.debug("Không chụp được trạng thái đăng: %s", exc)


async def atick(*, now: bool = False) -> None:
    """``tick`` for an async Playwright page: ``await page.screenshot``."""
    page = getattr(_local, "page", None)
    if page is None or not _due(now):
        return
    try:
        if page.url == "about:blank":
            return
        _local.taken_at = time.monotonic()
        _local.retry_gap = WATCHED_RETRY_SECONDS  # until this one succeeds
        image = page.screenshot(type="jpeg", quality=55, scale="css", timeout=4000)
        if inspect.isawaitable(image):
            image = await asyncio.wait_for(image, timeout=6)
        _replace(_local.path, image)
        _local.pending = False
        _local.retry_gap = 0.0
        _save_state()
    except (Exception, asyncio.CancelledError) as exc:  # noqa: BLE001 - a picture must never fail an upload
        if isinstance(exc, asyncio.CancelledError):
            raise
        logger.debug("Không chụp được trạng thái đăng: %s", exc)


async def astop() -> None:
    """Async ``stop``: one last picture, then stop watching."""
    await atick(now=True)
    _local.page = None


def stop() -> None:
    """Take one last picture (the result, or the error) and stop watching."""
    tick(now=True)
    _local.page = None


def look(name: str) -> dict | None:
    """The upload someone has enlarged, or None once it is gone. Asking is what keeps its pictures frequent."""
    _watch([name], WATCHED_GAP_SECONDS)
    return next(iter(snapshot(only=name)), None)


def look_at_all() -> list[dict]:
    """``snapshot`` for the page with every screen; asking is what keeps all their pictures fairly frequent."""
    shots = snapshot()
    _watch([shot["name"] for shot in shots if shot["status"] == "running"], WALL_GAP_SECONDS)
    return shots


def snapshot(*, only: str = "") -> list[dict]:
    """Uploads running now, and those that ended a moment ago, each with its latest picture.

    Files of uploads that have left the view are deleted on the way.
    """
    now = time.time()
    shots = []
    for state_path in sorted(live_dir().glob("*.json")):
        name = state_path.stem
        if only and name != only:
            continue
        with _files_lock:
            state = _read_state(state_path)
            if state is None:
                continue
            updated_at = state["updated_at"]
            running = state["status"] == "running"
            # "running" from before this process started is what a crash or restart left behind.
            leftover = running and updated_at < _STARTED_AT
            expired = now - updated_at > (RUNNING_STALE_SECONDS if running else FINISHED_KEEP_SECONDS)
            if expired and not running and _is_watched(name, WATCHED_GAP_SECONDS):
                expired = False  # do not pull a result away from someone who is looking at it
            if expired and (leftover or not running):
                _remove(state_path, state_path.with_suffix(".jpg"))
            if expired or leftover:
                continue
            image, image_age = _read_image(state_path.with_suffix(".jpg"), now)
        shots.append(
            {
                **state,
                "name": name,
                "seconds_old": max(0, int(now - updated_at)),
                "image": image,
                "image_seconds_old": image_age,
            }
        )
    if not only:
        _remove_orphan_pictures()
    return shots


def _read_state(path: Path) -> dict | None:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        return {**state, "updated_at": float(state["updated_at"]), "status": str(state["status"])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _read_image(path: Path, now: float) -> tuple[str, int]:
    try:
        taken_at = path.stat().st_mtime
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError:
        return "", 0
    return "data:image/jpeg;base64," + encoded, max(0, int(now - taken_at))


def _remove_orphan_pictures() -> None:
    """Pictures without a state file: ``begin`` writes the state first, so no running upload owns them."""
    with _files_lock:
        for picture in live_dir().glob("*.jpg"):
            if not picture.with_suffix(".json").exists():
                _remove(picture)


def _remove(*paths: Path) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:  # tried again on the next look
            logger.debug("Không xóa được ảnh theo dõi %s: %s", path.name, exc)


def _save_state() -> None:
    state = getattr(_local, "state", None)
    if state is None:
        return
    state["updated_at"] = time.time()
    try:
        _replace(_local.path.with_suffix(".json"), json.dumps(state, ensure_ascii=False).encode("utf-8"))
    except OSError as exc:  # the status is for watching only; it must never fail an upload
        logger.debug("Không ghi được trạng thái đăng: %s", exc)


def _replace(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    with _files_lock:
        os.replace(temporary, path)
