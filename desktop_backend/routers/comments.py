"""The Bình luận (comments) page: rules, the comment queue, and reading posts and comments through a profile."""
from __future__ import annotations

from core.account_alerts import verification_hold, verification_message

from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, Field

from application.engagement.first_comment import set_first_comment_sink

from profile_automation.commenters.base import CommentBlocked

_ID = Field(default="", max_length=40)


class RulePayload(BaseModel):
    id: str = _ID
    name: str = Field(default="", max_length=120)
    profile_id: str = Field(default="", max_length=12)
    platform: str = Field(default="", max_length=20)
    mode: str = Field(default="auto_reply", max_length=20)
    target: str = Field(default="", max_length=20)
    keywords: list[str] = Field(default_factory=list, max_length=30)
    post_urls: list[str] = Field(default_factory=list, max_length=60)
    compose: str = Field(default="ai_fallback", max_length=20)
    templates: list[str] = Field(default_factory=list, max_length=60)
    ai_style: str = Field(default="", max_length=20)
    ai_styles: list[str] = Field(default_factory=list, max_length=30)
    language: str = Field(default="", max_length=8)
    read_context: bool = True
    ai_extra: str = Field(default="", max_length=600)
    allow_links: bool = False
    match_mode: str = Field(default="all", max_length=20)
    include: list[str] = Field(default_factory=list, max_length=30)
    exclude: list[str] = Field(default_factory=list, max_length=30)
    scope: str = Field(default="all", max_length=20)
    require_review: bool = True
    enabled: bool = False
    daily_cap: int = 20
    max_per_run: int = 5
    interval_minutes: int = 30
    recent_posts: int = 5
    min_length: int = 0
    max_age_hours: int = 0
    max_chars: int = 0


class IdsPayload(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=500)


class EnabledPayload(BaseModel):
    enabled: bool


class TaskPayload(BaseModel):
    profile_id: str = Field(default="", max_length=12)
    platform: str = Field(default="", max_length=20)
    post_url: str = Field(default="", max_length=600)
    post_text: str = Field(default="", max_length=1000)
    content: str = Field(default="", max_length=2000)
    target_comment: dict[str, Any] | None = None
    send: bool = True
    force: bool = False


class ContentPayload(BaseModel):
    content: str = Field(default="", max_length=2000)


class RetryPayload(BaseModel):
    checked: bool = False


class AccountPayload(BaseModel):
    profile_id: str = Field(default="", max_length=12)
    platform: str = Field(default="", max_length=20)


class ReadPayload(AccountPayload):
    post_url: str = Field(default="", max_length=600)
    limit: int = 12


class SuggestPayload(BaseModel):
    platform: str = Field(default="", max_length=20)
    style: str = Field(default="", max_length=20)
    language: str = Field(default="", max_length=8)
    post_text: str = Field(default="", max_length=1000)
    comment_text: str = Field(default="", max_length=1000)
    comment_author: str = Field(default="", max_length=80)
    thread: list[str] = Field(default_factory=list, max_length=60)
    extra: str = Field(default="", max_length=400)
    max_chars: int = 0


class SettingsPayload(BaseModel):
    enabled: bool | None = None
    quiet_start: int | None = None
    quiet_end: int | None = None
    account_daily_cap: int | None = None
    account_hourly_cap: int | None = None
    min_gap_seconds: int | None = None


def _guard(operation):
    try:
        return operation()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CommentBlocked as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


def register_routes(app, context, protected) -> None:
    comments = context.comments
    # Posts Relay publishes get the profile's first comment through this queue.
    set_first_comment_sink(comments.queue_first_comment)

    @app.get("/api/comments", dependencies=protected)
    def comments_overview() -> dict:
        return comments.overview()

    @app.get("/api/comments/alerts", dependencies=protected)
    def comments_alerts() -> dict:
        return comments.alerts()

    @app.post("/api/comments/settings", dependencies=protected)
    def comments_settings(payload: SettingsPayload) -> dict:
        return comments.update_settings(payload.model_dump(exclude_none=True))

    @app.post("/api/comments/rules", dependencies=protected)
    def comments_rule_save(payload: RulePayload) -> dict:
        return _guard(lambda: comments.save_rule(payload.model_dump()))

    @app.post("/api/comments/rules/preview", dependencies=protected)
    def comments_rule_preview(payload: RulePayload) -> dict:
        return _guard(lambda: comments.preview_rule(payload.model_dump()))

    @app.post("/api/comments/rules/{rule_id}/enabled", dependencies=protected)
    def comments_rule_enabled(rule_id: str, payload: EnabledPayload) -> dict:
        return _guard(lambda: comments.set_rule_enabled(rule_id, payload.enabled))

    @app.post("/api/comments/rules/{rule_id}/run", dependencies=protected)
    def comments_rule_run(rule_id: str) -> dict:
        _guard(lambda: comments.run_rule_now(rule_id))
        return {"ok": True}

    @app.post("/api/comments/rules/{rule_id}/delete", dependencies=protected)
    def comments_rule_delete(rule_id: str) -> dict:
        _guard(lambda: comments.delete_rule(rule_id))
        return {"ok": True}

    @app.post("/api/comments/tasks", dependencies=protected)
    def comments_task_create(payload: TaskPayload) -> dict:
        return _guard(lambda: comments.create_task(payload.model_dump()))

    @app.post("/api/comments/tasks/approve", dependencies=protected)
    def comments_task_approve(payload: IdsPayload) -> dict:
        return {"count": _guard(lambda: comments.approve(payload.ids))}

    @app.post("/api/comments/tasks/cancel", dependencies=protected)
    def comments_task_cancel(payload: IdsPayload) -> dict:
        return {"count": _guard(lambda: comments.cancel(payload.ids))}

    @app.post("/api/comments/tasks/delete", dependencies=protected)
    def comments_task_delete(payload: IdsPayload) -> dict:
        return {"count": _guard(lambda: comments.delete_tasks(payload.ids))}

    @app.post("/api/comments/tasks/clear", dependencies=protected)
    def comments_task_clear() -> dict:
        return {"count": comments.clear_finished()}

    @app.post("/api/comments/tasks/{task_id}/content", dependencies=protected)
    def comments_task_content(task_id: str, payload: ContentPayload) -> dict:
        return _guard(lambda: comments.update_task(task_id, payload.content))

    @app.post("/api/comments/tasks/{task_id}/retry", dependencies=protected)
    def comments_task_retry(task_id: str, payload: RetryPayload) -> dict:
        return _guard(lambda: comments.retry(task_id, checked=payload.checked))

    @app.post("/api/comments/tasks/{task_id}/done", dependencies=protected)
    def comments_task_done(task_id: str) -> dict:
        return _guard(lambda: comments.mark_done(task_id))

    @app.post("/api/comments/tasks/{task_id}/send-now", dependencies=protected)
    def comments_task_send_now(task_id: str) -> dict:
        return _guard(lambda: comments.send_now(task_id))

    @app.post("/api/comments/accounts/resume", dependencies=protected)
    def comments_account_resume(payload: AccountPayload) -> dict:
        hold = verification_hold(payload.profile_id, payload.platform)
        if hold:
            raise HTTPException(status_code=409, detail=verification_message(hold))
        _guard(lambda: comments.resume_account(payload.profile_id, payload.platform))
        return {"ok": True}

    @app.post("/api/comments/posts", dependencies=protected)
    def comments_posts(payload: ReadPayload) -> dict:
        return _guard(lambda: comments.list_posts(payload.profile_id, payload.platform, payload.limit))

    @app.post("/api/comments/read", dependencies=protected)
    def comments_read(payload: ReadPayload) -> dict:
        return _guard(lambda: comments.read_comments(payload.profile_id, payload.platform, payload.post_url))

    @app.post("/api/comments/suggest", dependencies=protected)
    def comments_suggest(payload: SuggestPayload) -> dict:
        return _guard(lambda: comments.suggest(payload.model_dump()))
