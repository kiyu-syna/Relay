"""Browser adapters that read comments and send comments or replies, one per platform."""
from __future__ import annotations

from profile_automation.commenters.base import CommentAdapter


def adapter_for(platform: str) -> CommentAdapter:
    from profile_automation.commenters.facebook import FacebookCommenter
    from profile_automation.commenters.instagram import InstagramCommenter
    from profile_automation.commenters.threads import ThreadsCommenter
    from profile_automation.commenters.tiktok import TikTokCommenter
    from profile_automation.commenters.x import XCommenter
    from profile_automation.commenters.youtube import YouTubeCommenter

    adapters = {
        "tiktok": TikTokCommenter,
        "youtube": YouTubeCommenter,
        "facebook": FacebookCommenter,
        "instagram": InstagramCommenter,
        "x": XCommenter,
        "threads": ThreadsCommenter,
    }
    try:
        return adapters[platform]()
    except KeyError:
        raise ValueError(f"Nền tảng không được hỗ trợ: {platform}") from None
