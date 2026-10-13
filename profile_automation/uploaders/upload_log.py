from __future__ import annotations

from core.utils import logger


VIDEO_RULE = "=" * 20


def log_upload_section(
    platform: str,
    profile_id: str,
    video_id: str,
    phase: str,
    *,
    status: str = "",
    level: str = "info",
) -> None:
    """Mark the start or end of one platform's upload run (one line, no banner)."""
    heading = f"{phase.strip().upper()} ĐĂNG {platform.strip().upper()}"
    if status:
        heading += f" | {status.strip().upper()}"
    getattr(logger, level)(
        "[Đăng %s][Profile %s][Video %s] %s",
        platform.strip(),
        profile_id,
        video_id,
        heading,
    )


def log_video_banner(profile_id: str, video_id: str, platforms: list[str]) -> None:
    """One banner for the whole video, written once before platforms start in parallel."""
    logger.info(
        "%s ĐĂNG VIDEO %s | [Profile %s] | %s %s",
        VIDEO_RULE,
        video_id,
        profile_id,
        " + ".join(platforms) or "-",
        VIDEO_RULE,
    )


def log_video_summary(
    profile_id: str,
    video_id: str,
    total_seconds: float,
    outcomes: list[tuple[str, str, float, str]],
    *,
    level: str = "info",
) -> None:
    """Summary of every platform: (platform, status, seconds, reason)."""
    log = getattr(logger, level)
    log(
        "%s XONG VIDEO %s | [Profile %s] | tổng %.0f giây %s",
        VIDEO_RULE,
        video_id,
        profile_id,
        total_seconds,
        VIDEO_RULE,
    )
    for platform, status, seconds, reason in outcomes:
        line = "[Đăng video][Profile %s][Video %s]   %-9s %-10s %4.0f giây"
        values = [profile_id, video_id, platform, status, seconds]
        if reason:
            line += " | %s"
            values.append(reason)
        log(line, *values)
