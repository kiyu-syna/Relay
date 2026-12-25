from __future__ import annotations

import logging
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil
from core.patchright_runtime import sync_playwright

from services.browser.dialogs import answer_browser_dialogs, answer_dialogs
from services.browser import driver_watchdog, shared_browser_pump
from services.browser.fingerprint_traits import profile_fingerprint_args
from services.browser.local_chromium_config import (
    FINGERPRINT_CHROMIUM_MODE,
    LocalChromiumConfig,
    LocalChromiumError,
    LocalProxyConfig,
    _executable_major_version,
    classify_local_chromium_error,
    fingerprint_launch_args,
    local_chromium_recovery_action,
    normalized_path,
    resolve_local_chromium_config,
    summarize_local_chromium_error,
)
from services.browser.local_chromium_recovery import (
    _browser_processes_using,
    _cross_process_profile_lock,
    _profile_lock,
    ensure_local_profile_unlocked,
    inspect_local_chromium_profile,
    prepare_local_chromium_copy,
    quarantine_stale_profile_locks,
    wait_for_local_profile_unlocked,
)


LOGGER = logging.getLogger(__name__)
_PROFILE_HEALTH: dict[str, dict[str, Any]] = {}
_PROFILE_HEALTH_GUARD = threading.RLock()
_ACTIVE_SESSION_CONDITION = threading.Condition(threading.RLock())
_ACTIVE_SESSIONS: dict[str, dict[str, Any]] = {}
_LAUNCH_GUARDS: dict[str, threading.Lock] = {}
_LAUNCH_GUARDS_LOCK = threading.Lock()


def _launch_guard(key: str) -> threading.Lock:
    """One lock per browser profile, so tasks asking at the same moment share one launch."""
    with _LAUNCH_GUARDS_LOCK:
        return _LAUNCH_GUARDS.setdefault(key, threading.Lock())


class LocalPersistentBrowser:
    """Small Browser-compatible facade around a persistent context."""

    is_local_persistent = True

    def __init__(self, context):
        self._context = context
        self._connected = True

    @property
    def contexts(self) -> list:
        return [self._context] if self._connected else []

    def is_connected(self) -> bool:
        return self._connected

    def mark_closed(self) -> None:
        self._connected = False


class AttachedLocalBrowser:
    """Browser facade for a second Patchright client attached over local CDP."""

    is_local_persistent = True

    def __init__(self, browser):
        self._browser = browser

    @property
    def contexts(self) -> list:
        return list(self._browser.contexts)

    def is_connected(self) -> bool:
        return bool(self._browser.is_connected())


def _register_active_session(config: LocalChromiumConfig, attachments: int = 0) -> None:
    """Called by the thread that holds the browser open (the keeper)."""
    with _ACTIVE_SESSION_CONDITION:
        _ACTIVE_SESSIONS[config.key] = {
            "keeper": threading.current_thread(),
            "attachment_count": attachments,
            "closing": False,
        }
        _ACTIVE_SESSION_CONDITION.notify_all()


def _reserve_active_session(config: LocalChromiumConfig) -> bool:
    with _ACTIVE_SESSION_CONDITION:
        session = _ACTIVE_SESSIONS.get(config.key)
        if session is None or session.get("closing"):
            return False
        session["attachment_count"] = int(session.get("attachment_count") or 0) + 1
        return True


def _release_active_session(config: LocalChromiumConfig) -> threading.Thread | None:
    """Give the slot back. Returns the keeper when this was the browser's last user, so the caller can
    wait for the browser to be fully closed before anything else tries to open the same profile."""
    with _ACTIVE_SESSION_CONDITION:
        session = _ACTIVE_SESSIONS.get(config.key)
        if session is None:
            return None
        session["attachment_count"] = max(
            0,
            int(session.get("attachment_count") or 0) - 1,
        )
        _ACTIVE_SESSION_CONDITION.notify_all()
        return session.get("keeper") if session["attachment_count"] == 0 else None


def _close_wait(config: LocalChromiumConfig) -> None:
    keeper = _release_active_session(config)
    if keeper is not None and keeper is not threading.current_thread():
        keeper.join(timeout=60)


def _wait_for_active_session_attachments(config: LocalChromiumConfig) -> None:
    logged = False
    while True:
        with _ACTIVE_SESSION_CONDITION:
            session = _ACTIVE_SESSIONS.get(config.key)
            if session is None:
                return
            attachment_count = int(session.get("attachment_count") or 0)
            if attachment_count == 0:
                session["closing"] = True
                _ACTIVE_SESSIONS.pop(config.key, None)
                _ACTIVE_SESSION_CONDITION.notify_all()
                if logged:
                    LOGGER.info(
                        "Các tác vụ dùng chung Chromium đã hoàn tất; có thể đóng phiên: %s",
                        config.key,
                    )
                return
            if not logged:
                logged = True
                LOGGER.info(
                    "Giữ Chromium mở để chờ %s tác vụ đang dùng chung hoàn tất: %s",
                    attachment_count,
                    config.key,
                )
        # Outside the lock and through Patchright, so every attached task stays serviced.
        shared_browser_pump.sleep(0.3)


def _chrome_user_agent(executable_path: Path) -> str:
    """Use a normal Chrome UA so sites do not receive the HeadlessChrome token."""
    major = _executable_major_version(executable_path)
    if major is None:
        return ""
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{major}.0.0.0 Safari/537.36"
    )


def _record_health(
    key: str,
    status: str,
    error: object = "",
    **details: Any,
) -> None:
    with _PROFILE_HEALTH_GUARD:
        previous = _PROFILE_HEALTH.get(key, {})
        recovery_count = int(previous.get("recovery_count") or 0)
        if status == "recovered":
            recovery_count += 1
        _PROFILE_HEALTH[key] = {
            "provider": "local_chromium",
            "profile_key": key,
            "status": status,
            "last_error": str(error or ""),
            "recovery_count": recovery_count,
            "checked_at": datetime.now().isoformat(timespec="seconds"),
            "error_code": classify_local_chromium_error(error) if error else "",
            "suggested_action": (
                local_chromium_recovery_action(error) if error else ""
            ),
            **details,
        }


def get_local_chromium_health(
    profile_config: dict[str, Any],
) -> dict[str, Any]:
    try:
        config = resolve_local_chromium_config(profile_config)
        key = config.key
    except Exception as exc:
        return {
            "provider": "local_chromium",
            "profile_key": "",
            "status": "invalid",
            "last_error": str(exc),
            "recovery_count": 0,
            "checked_at": datetime.now().isoformat(timespec="seconds"),
        }
    with _PROFILE_HEALTH_GUARD:
        return dict(
            _PROFILE_HEALTH.get(
                key,
                {
                    "provider": "local_chromium",
                    "profile_key": key,
                    "status": "ready",
                    "last_error": "",
                    "recovery_count": 0,
                    "checked_at": "",
                },
            )
        )


def get_local_chromium_processes(
    profile_config: dict[str, Any],
) -> list[psutil.Process]:
    config = resolve_local_chromium_config(profile_config)
    return _browser_processes_using(config.user_data_dir)


def _launch_args(
    config: LocalChromiumConfig,
    *,
    safe_mode: bool = False,
    visible: bool = False,
    resource_saving: bool = False,
) -> list[str]:
    args = [
        f"--profile-directory={config.profile_directory}",
        *profile_fingerprint_args(config.fingerprint_seed, config.proxy),
        "--remote-debugging-address=127.0.0.1",
        "--remote-debugging-port=0",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-session-crashed-bubble",
        "--disable-blink-features=AutomationControlled",
        # Facebook and YouTube are reached over QUIC (UDP) first. On a network that drops UDP the tab can sit
        # on about:blank until the page times out; plain TCP/HTTP2 has no such wait.
        "--disable-quic",
        # A window nobody looks at (hidden, behind others, minimised) must not be slowed down: Chromium otherwise
        # freezes its tabs, and a page opened in one never gets to commit its first navigation.
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--disable-background-timer-throttling",
    ]
    # One --disable-features flag only (the last one wins), so every feature to switch off is collected here.
    disabled_features = ["CalculateNativeWinOcclusion"]
    if safe_mode:
        args.extend(
            (
                "--disable-extensions",
                "--disable-gpu",
                "--disable-background-mode",
            )
        )
        disabled_features.append("OptimizationHints")
    elif resource_saving and not visible:
        args.extend(
            (
                "--disable-extensions",
                "--disable-background-mode",
                "--disable-component-update",
                "--disable-default-apps",
                "--disable-notifications",
                "--disable-sync",
                "--mute-audio",
                "--no-service-autorun",
                # No renderer-process limit: tabs shared one process, so a Facebook upload in one tab starved the
                # YouTube tab opened beside it (its first navigation never committed).
                "--force-prefers-reduced-motion",
                "--disable-background-networking",
                "--disable-breakpad",
                "--disable-domain-reliability",
                "--js-flags=--max-old-space-size=256",
            )
        )
        disabled_features.extend(("OptimizationHints", "MediaRouter", "Translate", "AutofillServerCommunication"))
    args.append("--disable-features=" + ",".join(dict.fromkeys(disabled_features)))
    if config.background and (safe_mode or not config.headless) and not visible:
        # Fingerprint Chromium and safe-mode recovery require a headed browser.
        # Keep those fallback windows minimized when the common mode is hidden.
        args.extend(("--start-minimized", "--window-position=80,60", "--window-size=1280,720"))
    elif visible:
        args.append("--window-size=1280,900")
    elif config.headless:
        # Without a size, headless Chromium opens an 800px-wide page: Instagram then drops its "Create" button and
        # X/Facebook switch to a cramped layout, so uploads fail on pages that work in a normal window.
        args.append("--window-size=1366,900")
    return args


def local_chromium_launch_options(
    config: LocalChromiumConfig,
    *,
    safe_mode: bool = False,
    visible: bool = False,
    resource_saving: bool = False,
) -> dict[str, Any]:
    options: dict[str, Any] = {
        "user_data_dir": str(config.user_data_dir),
        "executable_path": str(config.executable_path),
        "headless": config.headless and not (safe_mode or visible or config.fingerprint_seed is not None),
        "no_viewport": True,
        "accept_downloads": True,
        "timeout": config.launch_timeout_ms,
        "args": _launch_args(
            config,
            safe_mode=safe_mode,
            visible=visible,
            resource_saving=resource_saving,
        ),
    }
    ignored_args = ["--enable-automation"]
    if not safe_mode and not resource_saving:
        ignored_args.append("--disable-extensions")
    options["ignore_default_args"] = ignored_args
    if options["headless"]:
        user_agent = _chrome_user_agent(config.executable_path)
        if user_agent:
            options["user_agent"] = user_agent
    if config.proxy is not None:
        options["proxy"] = config.proxy.as_playwright_options()
    return options


def _launch_persistent_browser(
    config: LocalChromiumConfig,
    *,
    max_attempts: int,
    delay: float,
    resource_saving: bool,
) -> tuple[object, object, object, LocalPersistentBrowser]:
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        manager = sync_playwright()
        playwright = None
        context = None
        safe_mode = attempt > 1
        try:
            if safe_mode:
                inspection = inspect_local_chromium_profile(
                    {
                        "browser": {
                            "user_data_dir": str(config.user_data_dir),
                            "executable_path": str(config.executable_path),
                            "profile_directory": config.profile_directory,
                            "headless": config.headless,
                            "background": config.background,
                            "launch_timeout_ms": config.launch_timeout_ms,
                            "fingerprint_mode": (
                                FINGERPRINT_CHROMIUM_MODE if config.fingerprint_seed is not None else "system"
                            ),
                            "fingerprint_seed": config.fingerprint_seed,
                            "proxy": (
                                {
                                    "enabled": True,
                                    **config.proxy.as_playwright_options(),
                                }
                                if config.proxy
                                else {}
                            ),
                        }
                    },
                    repair_stale_locks=True,
                )
                if not inspection.get("ready"):
                    raise LocalChromiumError(str(inspection.get("message") or ""))
            _record_health(
                config.key,
                "recovering" if safe_mode else "starting",
                safe_mode=safe_mode,
                attempt=attempt,
                max_attempts=max_attempts,
            )
            playwright = manager.start()
            context = playwright.chromium.launch_persistent_context(
                **local_chromium_launch_options(
                    config,
                    safe_mode=safe_mode,
                    resource_saving=resource_saving,
                )
            )
            answer_dialogs(context)
            browser = LocalPersistentBrowser(context)
            _record_health(
                config.key,
                "recovered" if safe_mode else "healthy",
                safe_mode=safe_mode,
                attempt=attempt,
                max_attempts=max_attempts,
            )
            return manager, playwright, context, browser
        except Exception as exc:
            last_error = exc
            _record_health(
                config.key,
                "unhealthy",
                summarize_local_chromium_error(exc),
                safe_mode=safe_mode,
                attempt=attempt,
                max_attempts=max_attempts,
            )
            if context is not None:
                try:
                    context.close()
                except Exception:
                    pass
            try:
                if playwright is not None:
                    playwright.stop()
            except Exception:
                pass
            if attempt < max_attempts and delay:
                time.sleep(delay)
    raise LocalChromiumError(
        f"Không thể mở Chromium profile sau {max_attempts} lần: "
        f"{summarize_local_chromium_error(last_error)}"
    ) from last_error


def _running_browser_cdp_endpoint(config: LocalChromiumConfig) -> str:
    """Read the loopback CDP endpoint exposed by a Dyna-launched Chromium."""
    port_file = config.user_data_dir / "DevToolsActivePort"
    try:
        first_line = port_file.read_text(encoding="utf-8").splitlines()[0].strip()
        port = int(first_line)
    except (OSError, UnicodeError, ValueError, IndexError):
        return ""
    if not 1 <= port <= 65535:
        return ""
    if config.fingerprint_seed is not None:
        seed_arg = fingerprint_launch_args(config.fingerprint_seed)[0]
        for process in _browser_processes_using(config.user_data_dir):
            try:
                if (
                    normalized_path(process.exe()) == normalized_path(config.executable_path)
                    and seed_arg in process.cmdline()
                ):
                    break
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                continue
        else:
            return ""
    return f"http://127.0.0.1:{port}"


def _wait_on_any_page(context, milliseconds: int) -> None:
    pages = [page for page in context.pages if not page.is_closed()]
    if not pages:
        raise LocalChromiumError("Không có tab để chờ.")
    pages[0].wait_for_timeout(milliseconds)


def _pump_attachment(browser, milliseconds: int) -> None:
    """Wait through this thread's own Patchright connection (see shared_browser_pump)."""
    for context in browser.contexts:
        _wait_on_any_page(context, milliseconds)
        return
    raise LocalChromiumError("Không có context để chờ.")


def _attach_to_running_browser(
    config: LocalChromiumConfig,
    *,
    reserve: bool = True,
    endpoint_wait_seconds: float = 0,
):
    """Attach a new Patchright client to the running Chromium.

    ``reserve=False`` is for a caller whose session slot was already counted; that caller then
    releases the slot itself when this returns None.
    """
    if reserve and not _reserve_active_session(config):
        return None
    deadline = time.monotonic() + max(0.0, endpoint_wait_seconds)
    endpoint = _running_browser_cdp_endpoint(config)
    while not endpoint and time.monotonic() < deadline:
        time.sleep(0.2)
        endpoint = _running_browser_cdp_endpoint(config)
    if not endpoint:
        if reserve:
            _release_active_session(config)
        return None
    manager = sync_playwright()
    playwright = None
    try:
        playwright = manager.start()
        browser = playwright.chromium.connect_over_cdp(
            endpoint,
            timeout=config.launch_timeout_ms,
        )
        if not browser.contexts:
            raise LocalChromiumError("Chromium đang chạy nhưng CDP không có context.")
        answer_browser_dialogs(browser)
        return manager, playwright, AttachedLocalBrowser(browser)
    except Exception as exc:
        try:
            if playwright is not None:
                playwright.stop()
        except Exception:
            pass
        if reserve:
            _release_active_session(config)
        LOGGER.warning("Không thể dùng chung Chromium đang chạy qua CDP: %s", exc)
        return None


class _BrowserKeeper(threading.Thread):
    """Launches Chromium and keeps it open until every attached task has finished.

    Patchright's sync API only services a connection while its own thread is inside a Patchright
    call. This thread does nothing but wait through Patchright, so the tasks attached to the
    browser (scan, TikTok, Facebook, YouTube...) never hang on a busy launching thread.
    """

    def __init__(
        self,
        config: LocalChromiumConfig,
        *,
        max_attempts: int,
        delay: float,
        resource_saving: bool,
    ):
        super().__init__(name=f"chromium-keeper-{config.key}", daemon=True)
        self.config = config
        self.max_attempts = max_attempts
        self.delay = delay
        self.resource_saving = resource_saving
        self.ready = threading.Event()
        self.error: BaseException | None = None

    def run(self) -> None:
        config = self.config
        try:
            with _profile_lock(config.key), _cross_process_profile_lock(config.key):
                if not wait_for_local_profile_unlocked(config):
                    if _browser_processes_using(config.user_data_dir):
                        ensure_local_profile_unlocked(config)
                    else:
                        LOGGER.info(
                            "Dọn file khóa tồn đọng trước khi mở Chromium: %s",
                            config.key,
                        )
                        quarantine_stale_profile_locks(config)
                manager, playwright, context, browser = _launch_persistent_browser(
                    config,
                    max_attempts=self.max_attempts,
                    delay=self.delay,
                    resource_saving=self.resource_saving,
                )
                # One slot for the task that asked for this browser, released when it is done.
                _register_active_session(config, attachments=1)
                shared_browser_pump.register(lambda ms: _wait_on_any_page(context, ms))
                self.ready.set()
                try:
                    _wait_for_active_session_attachments(config)
                finally:
                    shared_browser_pump.unregister()
                    browser.mark_closed()
                    try:
                        context.close()
                    except Exception:
                        pass
                    try:
                        playwright.stop()
                    except Exception:
                        pass
                    if not wait_for_local_profile_unlocked(config, timeout_seconds=10):
                        remaining_processes = _browser_processes_using(config.user_data_dir)
                        if remaining_processes:
                            LOGGER.warning(
                                "Chromium chưa đóng hoàn toàn; còn %s tiến trình đang dùng Profile %s.",
                                len(remaining_processes),
                                config.key,
                            )
                        else:
                            LOGGER.debug(
                                "Chromium đã đóng; file khóa tạm sẽ được dọn ở lần mở tiếp theo: %s",
                                config.key,
                            )
        except BaseException as exc:
            if self.ready.is_set():
                LOGGER.warning("Lỗi khi đóng Chromium %s: %s", config.key, exc)
            else:
                self.error = exc
        finally:
            self.ready.set()


@contextmanager
def connected_local_chromium_profile(
    profile_config: dict[str, Any],
    *,
    attempts: int = 2,
    retry_delay_seconds: float = 1,
    resource_saving: bool = False,
):
    config = resolve_local_chromium_config(profile_config)
    keeper = None
    # Decide and launch under one lock: a task arriving while the browser is still starting waits
    # here, then finds it running and attaches instead of opening a second browser.
    with _launch_guard(config.key):
        inspection = inspect_local_chromium_profile(
            profile_config,
            repair_stale_locks=True,
        )
        if inspection.get("code") == "profile_in_use" and not _running_browser_cdp_endpoint(config):
            # Nobody Relay drives holds the profile: a sign-in window left open. Close it politely and go on.
            if close_manual_profile_browser(profile_config):
                inspection = inspect_local_chromium_profile(profile_config, repair_stale_locks=True)
        if inspection.get("ready"):
            keeper = _BrowserKeeper(
                config,
                max_attempts=max(1, int(attempts)),
                delay=max(0.0, float(retry_delay_seconds)),
                resource_saving=resource_saving,
            )
            keeper.start()
            keeper.ready.wait()
            if keeper.error is not None:
                raise keeper.error
    if keeper is None:
        if inspection.get("code") == "profile_in_use":
            attached = _attach_to_running_browser(config)
            if attached is not None:
                _manager, playwright, browser = attached
                _record_health(config.key, "healthy", attached=True)
                shared_browser_pump.register(lambda ms: _pump_attachment(browser, ms))
                watch = driver_watchdog.register(playwright)
                try:
                    yield browser
                finally:
                    shared_browser_pump.unregister()
                    try:
                        playwright.stop()
                    except Exception:
                        pass
                    finally:
                        driver_watchdog.unregister(watch)
                    _close_wait(config)
                return
        raise LocalChromiumError(
            f"{inspection.get('message')} {inspection.get('suggested_action')}".strip()
        )
    # The keeper only holds the browser. Every task, this one included, attaches over CDP, so
    # nobody depends on the launching thread being busy inside Patchright.
    attached = _attach_to_running_browser(config, reserve=False, endpoint_wait_seconds=10)
    if attached is None:
        _release_active_session(config)
        keeper.join(timeout=60)
        raise LocalChromiumError("Không kết nối được Chromium vừa mở qua CDP.")
    _manager, playwright, browser = attached
    shared_browser_pump.register(lambda ms: _pump_attachment(browser, ms))
    watch = driver_watchdog.register(playwright)
    try:
        yield browser
    finally:
        shared_browser_pump.unregister()
        try:
            playwright.stop()
        except Exception:
            pass
        finally:
            driver_watchdog.unregister(watch)
        _close_wait(config)


def _is_automation_browser(process: "psutil.Process") -> bool:
    try:
        command = " ".join(process.cmdline())
    except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
        return True  # cannot tell: treat it as ours and leave it alone
    return "--remote-debugging-port" in command or "--remote-debugging-pipe" in command


def close_manual_profile_browser(profile_config: dict[str, Any], *, timeout_seconds: float = 15.0) -> bool:
    """Close a Chrome window a person left open on this profile (a sign-in window), asking it to quit so cookies get saved.

    Browsers driven by Relay itself are never touched. Returns True once nothing is using the profile; a window that
    ignores the request is not killed (that would lose the sign-in it holds) and gives False.
    """
    config = resolve_local_chromium_config(profile_config)
    return close_manual_chromium_window(config.user_data_dir, timeout_seconds=timeout_seconds)


def close_manual_chromium_window(user_data_dir: Path, *, timeout_seconds: float = 15.0) -> bool:
    """Ask a manual window to close even when it has yet to write its profile files."""
    processes = _browser_processes_using(user_data_dir)
    if not processes:
        return True
    if any(_is_automation_browser(process) for process in processes):
        return False
    pids = {process.pid for process in processes}
    roots = []
    for process in processes:
        try:
            if process.ppid() not in pids:
                roots.append(process)
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
    alive = list(processes)
    for round_number in range(2):  # a second polite request, in case Chrome was busy starting when the first came
        for process in roots or processes:
            if process not in alive:
                continue
            try:
                # No /F: taskkill then sends the window a normal "close", which lets Chrome write its cookies out.
                result = subprocess.run(
                    ["taskkill", "/PID", str(process.pid)],
                    capture_output=True,
                    timeout=10,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                LOGGER.info(
                    "taskkill %s -> %s %s",
                    process.pid,
                    getattr(result, "returncode", "?"),
                    (getattr(result, "stdout", b"") or getattr(result, "stderr", b"") or b"")[:160],
                )
            except Exception as exc:
                LOGGER.warning("Không gửi được yêu cầu đóng tới Chrome %s: %s", process.pid, exc)
        _, alive = psutil.wait_procs(alive, timeout=timeout_seconds / 2)
        if not alive:
            break
    LOGGER.info("Đã đóng cửa sổ Chrome thủ công của %s (còn %s tiến trình).", user_data_dir, len(alive))
    return not alive


def close_local_chromium_profile(profile_config: dict[str, Any]) -> None:
    config = resolve_local_chromium_config(profile_config)
    processes = _browser_processes_using(config.user_data_dir)
    if not processes:
        _record_health(config.key, "closed")
        return

    matching_pids = {process.pid for process in processes}
    roots: list[psutil.Process] = []
    for process in processes:
        try:
            if process.ppid() not in matching_pids:
                roots.append(process)
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
    roots = roots or processes
    for process in roots:
        try:
            process.terminate()
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
    _, alive = psutil.wait_procs(roots, timeout=5)
    for process in alive:
        try:
            process.kill()
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            pass
    _record_health(config.key, "closed")


def create_local_background_page(context):
    try:
        return context.new_page()
    except Exception as exc:
        raise LocalChromiumError(
            "Không thể tạo tab automation trong local Chromium."
        ) from exc
