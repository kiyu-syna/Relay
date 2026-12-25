"""Delete a published post from the queue: finds the job's link, drives the profile's browser, records the result."""
from __future__ import annotations

import asyncio
from core.account_alerts import AccountVerificationRequired, account_activity, report_account_issue, require_verified_account
import threading
from datetime import datetime, timezone

import core.config as config
from core.utils import logger
from application.workflows.video_job_store import VideoJobStore
from profile_automation.uploaders.post_removal import REMOVABLE_PLATFORMS, post_key, remove_post
from services.browser.async_browser import connected_browser_profile
from services.browser.profile_browser_lock import profile_browser_lock


def _job_created(job: dict) -> float:
    try:
        return datetime.fromisoformat(str(job.get("created_at") or "")).timestamp()
    except ValueError:
        return 0.0


async def _run_in_browser(profile: dict, profile_id: str, platform: str, url: str, posted_after: float = 0) -> None:
    browser_id = str((profile.get(platform) or {}).get("gemlogin_profile_id") or profile_id).strip()
    async with connected_browser_profile(browser_id, config.API_URL, profile_config=profile) as session:
        page = await session.new_page()
        try:
            await remove_post(page, platform, url, posted_after)
        finally:
            try:
                await page.close()
            except Exception:
                pass


class PostRemovalService:
    def __init__(self, profiles, jobs: VideoJobStore | None = None, runner=None) -> None:
        self.profiles = profiles
        self.jobs = jobs or VideoJobStore()
        self._runner = runner or (lambda *args: asyncio.run(_run_in_browser(*args)))
        self._running: set[tuple[str, str, str]] = set()
        self._lock = threading.Lock()

    def start(self, profile_id: str, video_id: str, platform: str) -> dict:
        """Check the request, then delete in the background; the job's platform state carries the outcome."""
        profile_id, video_id = str(profile_id), str(video_id)
        platform = str(platform or "").strip().lower()
        if platform not in REMOVABLE_PLATFORMS:
            raise ValueError("Relay chưa xoá được bài trên nền tảng này.")
        require_verified_account(profile_id, platform)
        job = self.jobs.get_job(profile_id, video_id)
        if job is None:
            raise KeyError(f"{profile_id}:{video_id}")
        state = (job.get("platforms") or {}).get(platform) or {}
        if state.get("removal") == "removed":
            raise ValueError("Bài này đã được xoá rồi.")
        url = str(state.get("post_url") or "")
        if state.get("status") != "success" or not post_key(platform, url):
            raise ValueError("Relay không có link của bài này nên không xoá được. Hãy xoá tay trên nền tảng.")
        key = (profile_id, video_id, platform)
        with self._lock:
            if key in self._running:
                raise RuntimeError("Bài này đang được xoá.")
            self._running.add(key)
        profile = self.profiles.load(profile_id)
        job = self.jobs.set_platform_removal(profile_id, video_id, platform, "removing")
        threading.Thread(
            target=self._work, args=(key, profile, url, _job_created(job)), daemon=True, name=f"remove-post-{profile_id}-{video_id}"
        ).start()
        return job

    def recover(self) -> None:
        """A deletion cut off by closing Relay has an unknown outcome; say so instead of spinning for ever."""
        for job in self.jobs.list_jobs(include_dismissed=True):
            for platform, state in (job.get("platforms") or {}).items():
                if state.get("removal") == "removing":
                    self.jobs.set_platform_removal(
                        job["profile_id"], job["video_id"], platform, "failed",
                        error="Relay đã tắt khi đang xoá. Hãy mở bài kiểm tra trước khi xoá lại.",
                    )

    def _work(self, key: tuple[str, str, str], profile: dict, url: str, posted_after: float) -> None:
        profile_id, video_id, platform = key
        outcome, error = "removed", ""
        try:
            browser_lock = profile_browser_lock(profile_id)
            with browser_lock:
                require_verified_account(profile_id, platform)
                account_activity(profile, platform, "post_removal", video_id)
                self._runner(profile, profile_id, platform, url, posted_after)
            logger.info("[Xoá bài][Profile %s] Đã xoá bài %s: %s", profile_id, platform, url)
        except Exception as exc:  # noqa: BLE001 - every failure must reach the person
            outcome, error = "failed", str(exc).split("\n")[0][:300]
            if not isinstance(exc, AccountVerificationRequired):
                report_account_issue(profile_id, platform, "post_removal", error)
            logger.warning("[Xoá bài][Profile %s] Không xoá được bài %s %s: %s", profile_id, platform, url, error)
        finally:
            try:
                stamp = datetime.now(timezone.utc).isoformat(timespec="seconds") if outcome == "removed" else ""
                self.jobs.set_platform_removal(profile_id, video_id, platform, outcome, error=error, removed_at=stamp)
            finally:
                with self._lock:
                    self._running.discard(key)
