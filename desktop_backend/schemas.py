from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from application.workflows.video_job_store import PLATFORMS


class ProfilePayload(BaseModel):
    profile: dict[str, Any]


class CreateProfilePayload(BaseModel):
    id: str = Field(min_length=1)
    name: str = ""


class SourceTestPayload(BaseModel):
    source: dict[str, Any]


class SeenStatePayload(BaseModel):
    data: dict[str, Any]


class DiagnosticPayload(BaseModel):
    profile_id: str | None = None


class BrowserRuntimeInstallPayload(BaseModel):
    source_executable: str = Field(min_length=1)
    runtime_id: str = ""


class LocalProfileOpenPayload(BaseModel):
    language: Literal["vi", "en", "zh"] = "vi"


class LocalProfileSetupPayload(LocalProfileOpenPayload):
    executable_path: str = ""
    fingerprint_mode: Literal["system", "fingerprint_chromium"] = "system"
    fingerprint_runtime_id: str = Field(default="", max_length=64)


class LocalProfileCheckPayload(BaseModel):
    repair_stale_locks: bool = True


class TestUploadPayload(BaseModel):
    confirmed: bool = False


class IntegrationPayload(BaseModel):
    enabled: bool


class SettingsPayload(BaseModel):
    settings: dict[str, Any]


class TranslationConfigPayload(BaseModel):
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    endpoint: str = Field(min_length=1)
    api_key: str = ""


class TranslationTestPayload(BaseModel):
    text: str = ""
    prompt: str = ""


class ExtensionTranslatePayload(BaseModel):
    text: str = Field(min_length=1, max_length=10000)
    language: str = Field(min_length=1, max_length=16)


class JobActionPayload(BaseModel):
    profile_id: str = Field(min_length=1)
    video_id: str = Field(min_length=1)


class CalendarVideoPayload(BaseModel):
    profile_id: str = Field(min_length=1, max_length=32)
    video_id: str = Field(min_length=1, max_length=128)


class CalendarMovePayload(BaseModel):
    class Move(BaseModel):
        profile_id: str = Field(min_length=1, max_length=32)
        video_id: str = Field(min_length=1, max_length=128)
        scheduled_at: str | None = Field(default=None, max_length=64)

    moves: list[Move] = Field(min_length=1, max_length=200)
    allow_over_limit: bool = False


class CalendarPlanPayload(BaseModel):
    videos: list[CalendarVideoPayload] = Field(min_length=1, max_length=200)
    start_day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    per_day: int = Field(default=1, ge=1, le=20)
    day_step: int = Field(default=1, ge=1, le=30)
    hours: list[str] = Field(default_factory=list, max_length=20)
    window_start: str = Field(default="10:00", pattern=r"^\d{1,2}:\d{2}$")
    window_end: str = Field(default="21:00", pattern=r"^\d{1,2}:\d{2}$")
    jitter_minutes: int = Field(default=0, ge=0, le=120)


class JobSchedulePayload(BaseModel):
    profile_id: str = Field(min_length=1)
    video_id: str = Field(min_length=1)
    scheduled_at: str = Field(default="", max_length=64)
    publish_now: bool = False


class JobCaptionPayload(BaseModel):
    profile_id: str = Field(min_length=1)
    video_id: str = Field(min_length=1)
    caption: str = Field(default="", max_length=4000)


class ExtensionJobPayload(BaseModel):
    profile_id: str = Field(min_length=1, pattern=r"^\d+$")
    video_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    file_path: str = Field(min_length=1, max_length=4096)
    source_url: str = Field(default="", max_length=4096)
    description: str = Field(default="", max_length=10000)
    create_time: int = 0
    duration_ms: int = 0
    like_count: int = 0
    play_count: int = 0
    author_uid: str = Field(default="", max_length=256)
    author_nickname: str = Field(default="", max_length=512)
    download_url: str = Field(default="", max_length=8192)
    download_id: int = 0
    platforms: list[str] = Field(default_factory=list, max_length=len(PLATFORMS))
    caption: str = Field(default="", max_length=10000)


class ManualPublishTargetPayload(BaseModel):
    profile_id: str = Field(min_length=1, pattern=r"^\d+$")
    platforms: list[str] = Field(min_length=1, max_length=len(PLATFORMS))
    youtube_video_type: Literal["shorts", "regular"] | None = None


class ManualPublishItemPayload(BaseModel):
    file_path: str = Field(min_length=1, max_length=4096)
    caption: str = Field(min_length=1, max_length=10000)
    scheduled_at: str = Field(default="", max_length=64)
    cover_path: str = Field(default="", max_length=4096)
    youtube_title: str = Field(default="", max_length=100)
    image_paths: list[str] = Field(default_factory=list, max_length=10)


class PostRemovalPayload(BaseModel):
    profile_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    video_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    platform: str = Field(pattern=r"^(tiktok|youtube|facebook|x|instagram|threads)$")


class ManualPublishPayload(BaseModel):
    file_paths: list[str] = Field(default_factory=list)
    caption: str = Field(default="", max_length=10000)
    batch_name: str = Field(default="", max_length=160)
    hold_unscheduled: bool = False
    items: list[ManualPublishItemPayload] = Field(default_factory=list)
    targets: list[ManualPublishTargetPayload] = Field(min_length=1, max_length=50)


class DouyinSelectionCreatePayload(BaseModel):
    source_url: str = Field(min_length=1, max_length=4096)


class DouyinSelectionVideoPayload(BaseModel):
    video_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    source_url: str = Field(default="", max_length=4096)
    description: str = Field(default="", max_length=10000)
    author_uid: str = Field(default="", max_length=256)
    author_nickname: str = Field(default="", max_length=512)
    create_time: int = 0
    duration_ms: int = 0
    like_count: int = 0
    play_count: int = 0
    thumbnail_url: str = Field(default="", max_length=8192)
    download_url: str = Field(default="", max_length=8192)
    download_urls: list[str] = Field(default_factory=list, max_length=12)
    referer: str = Field(default="", max_length=4096)
    user_agent: str = Field(default="", max_length=1024)
    selected_order: int = Field(default=0, ge=0, le=50)
    content_type: str = Field(default="video", max_length=32)


class ExtensionSavePayload(DouyinSelectionVideoPayload):
    share_count: int = 0
    collect_count: int = 0
    width: int = 0
    height: int = 0
    # Shift was held: Relay comes to the front with the auto translate settings of this video.
    translate: bool = False


class DouyinSelectionCompletePayload(BaseModel):
    items: list[DouyinSelectionVideoPayload] = Field(min_length=1, max_length=50)


class DouyinSelectionPublishItemPayload(BaseModel):
    video_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    caption: str = Field(min_length=1, max_length=10000)
    scheduled_at: str = Field(default="", max_length=64)
    cover_path: str = Field(default="", max_length=4096)
    youtube_title: str = Field(default="", max_length=100)


class DouyinSelectionPublishPayload(BaseModel):
    batch_name: str = Field(default="", max_length=160)
    hold_unscheduled: bool = False
    items: list[DouyinSelectionPublishItemPayload] = Field(min_length=1, max_length=50)
    targets: list[ManualPublishTargetPayload] = Field(min_length=1, max_length=50)


class PublisherReadyCheckPayload(BaseModel):
    targets: list[ManualPublishTargetPayload] = Field(min_length=1, max_length=50)
    force: bool = True


class AssistantCaptionPayload(BaseModel):
    original_description: str = Field(default="", max_length=10000)
    instruction: str = Field(default="", max_length=4000)
    video_label: str = Field(default="", max_length=512)


class CaptionPromptTestPayload(BaseModel):
    prompt: str = Field(default="", max_length=4000)


