"""Keeps a recent picture and the current step of each upload, so whoever started a publish can watch it.

``tracked`` wraps an uploader's ``upload``: it opens the entry and records how it ended. The uploader
calls ``note`` with each step and ``watch`` with its page. The waits it already makes
(``shared_browser_pump.sleep``) then call ``tick``, which saves ``runtime/state/live/<name>.jpg`` only at
important moments: a new step, a warning or error note (a CAPTCHA, for one), and the end (``stop``).
A slow heartbeat covers a page that goes quiet; the step sits beside the picture in ``<name>.json``. It works the same with the browser
shown or headless. Pictures are taken on the uploader's own thread, as Playwright requires, and a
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
RUNNING_STALE_SECONDS = 1800  # a video conversion can run this long without a new step
FINISHED_KEEP_SECONDS = 90
_STARTED_AT = time.time()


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


def begin(platform: str, profile_id: str) -> None:
    _local.reset()
    _local.page = None
    _local.path = live_dir() / f"{platform}_{profile_id}.jpg"
    _local.state = {
        "platform": platform,
        "profile_id": profile_id,
        "step": 0,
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


def finish(succeeded: bool, *, error: str = "", post_url: str = "") -> None:
    state = getattr(_local, "state", None)
    if state is None:
        return
    state["status"] = "done" if succeeded else "failed"
    if not succeeded and error:
        state.update(error=error, message=error, level="error")
    if succeeded and post_url:
        state["post_url"] = post_url
    _save_state()
    _local.state = None


def watch(page, name: str) -> None:
    _local.page = page
    _local.path = live_dir() / f"{name}.jpg"
    _local.taken_at = 0.0  # nothing taken yet: the first loaded page gets a picture
    # ``pending`` is kept: a note made before the page was watched still wants its picture.


def _due(now: bool) -> bool:
    """Whether a picture should be taken now: forced, an important moment is waiting, or the page is silent."""
    if now:
        return True
    elapsed = time.monotonic() - _local.taken_at
    if getattr(_local, "pending", False):
        return elapsed >= MIN_GAP_SECONDS  # several important notes in a burst share one picture
    return HEARTBEAT_SECONDS > 0 and elapsed >= HEARTBEAT_SECONDS


def tick(*, now: bool = False) -> None:
    page = getattr(_local, "page", None)
    if page is None or not _due(now):
        return
    try:
        if page.url == "about:blank":
            return
        _local.taken_at = time.monotonic()
        image = page.screenshot(type="jpeg", quality=55, scale="css", timeout=4000)
        _replace(_local.path, image)
        _local.pending = False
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
        image = page.screenshot(type="jpeg", quality=55, scale="css", timeout=4000)
        if inspect.isawaitable(image):
            image = await asyncio.wait_for(image, timeout=6)
        _replace(_local.path, image)
        _local.pending = False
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


def snapshot() -> list[dict]:
    """Uploads running now, and those that ended a moment ago, each with its latest picture."""
    now = time.time()
    shots = []
    for state_path in sorted(live_dir().glob("*.json")):
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            updated_at = float(state["updated_at"])
            running = state["status"] == "running"
        except (OSError, ValueError, KeyError, TypeError):
            continue
        # "running" from before this process started is what a crash or restart left behind.
        if running and updated_at < _STARTED_AT:
            continue
        if now - updated_at > (RUNNING_STALE_SECONDS if running else FINISHED_KEEP_SECONDS):
            continue
        image = ""
        try:
            data = state_path.with_suffix(".jpg").read_bytes()
            image = "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
        except OSError:
            pass
        shots.append(
            {**state, "name": state_path.stem, "seconds_old": max(0, int(now - updated_at)), "image": image}
        )
    return shots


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
    os.replace(temporary, path)
