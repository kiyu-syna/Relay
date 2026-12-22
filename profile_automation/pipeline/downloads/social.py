"""Download a tracked YouTube, Facebook or Instagram video with yt-dlp.

It is the same downloader as pasting a link in the media library: public videos only, no account
cookies, and only the single-video extractors of these sites may run.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Optional

import core.config as config
from core.utils import console, logger
from profile_automation.pipeline.downloads.captions import get_social_tracking_download_path
from services.runtime.workload_coordinator import WorkloadCancelled, workload_slot


class SocialDownloadError(RuntimeError):
    """Why the video could not be downloaded, worded for the queue."""


def _download_once(video, profile_id: str, profile_config: Optional[dict], cancel_event=None) -> str:
    from services.media_ingest.video_download import VideoDownloadError, download_link

    platform = str(getattr(video, "platform", "") or "")
    target = Path(
        get_social_tracking_download_path(
            platform, profile_id, video.aweme_id, (profile_config or {}).get("save_dir")
        )
    )
    # yt-dlp empties the folder it works in before each attempt, so it gets one of its own.
    work_dir = target.parent / f".download_{video.aweme_id}"
    try:
        console.print(f"[cyan]   → Đang tải video {platform} {video.aweme_id} bằng yt-dlp...[/]")
        try:
            result = download_link(video.share_url, work_dir, cancel=cancel_event)
        except VideoDownloadError as exc:
            raise SocialDownloadError(str(exc) or "Không tải được video.") from exc
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(result["path"], target)
        if not result.get("has_audio", True):
            logger.warning("[Profile %s] Video %s không có tiếng.", profile_id, video.aweme_id)
        console.print(f"[green]   → Đã tải xong video {platform}: {target}[/]")
        return str(target)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def download_social_video(
    video,
    profile_id: str,
    gemlogin_profile_id: str = "",
    api_url: str = config.API_URL,
    *,
    priority: int = 100,
    cancel_event=None,
    profile_config: Optional[dict] = None,
) -> Optional[str]:
    """Same call as the TikTok and Douyin downloaders; raises SocialDownloadError with the reason."""
    del gemlogin_profile_id, api_url  # no browser is needed
    try:
        with workload_slot(
            "download",
            profile_id=profile_id,
            video_id=video.aweme_id,
            priority=priority,
            cancel_event=cancel_event,
        ):
            return _download_once(video, profile_id, profile_config, cancel_event)
    except (WorkloadCancelled, SocialDownloadError):
        raise
    except Exception as exc:  # noqa: BLE001 - shown in the queue
        logger.exception("[Profile %s] Lỗi tải video %s: %s", profile_id, video.aweme_id, exc)
        raise SocialDownloadError(f"Không tải được video: {exc}") from exc
