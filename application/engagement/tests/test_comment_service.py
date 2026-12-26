import asyncio
import json
import random
from datetime import datetime

import pytest

from application.engagement import comment_ai
from application.engagement.comment_service import CommentService, ProfileBusy, in_quiet_hours, quiet_end_after
from application.engagement.comment_store import CommentStore
from profile_automation.commenters.base import Comment, CommentBlocked, CommentUnavailable, NotSupported, OwnAccount, Post, SendOutcome

NOON = datetime(2026, 12, 21, 12, 0, 0).timestamp()
POST = "https://www.tiktok.com/@me/video/7000000000000000001"


class Clock:
    def __init__(self, start=NOON):
        self.now = start

    def __call__(self):
        return self.now


class Profiles:
    def load(self, profile_id):
        if profile_id not in {"5", "6"}:
            raise FileNotFoundError(profile_id)
        return {"id": profile_id, "name": f"P{profile_id}"}


class FakeAdapter:
    def __init__(self):
        self.comments = [
            Comment(id="c1", post_url=POST, text="Giá bao nhiêu vậy?", author="An", author_id="an"),
            Comment(id="c2", post_url=POST, text="ok", author="Bình", author_id="binh"),
            Comment(id="c3", post_url=POST, text="Cảm ơn mọi người", author="Me", author_id="me"),
            Comment(id="c4", post_url=POST, text="Trả lời: hay", author="Chi", author_id="chi", is_reply=True, parent_id="c1"),
        ]
        self.sent = []
        self.outcome = SendOutcome("ok", comment_id="new1", url=POST)
        self.raise_on_send = None
        self.submit_before_raise = False
        self.own_calls = 0
        self.reads = 0
        self.limits = []

    async def own_account(self, page):
        self.own_calls += 1
        return OwnAccount(profile_url="https://www.tiktok.com/@me", handle="me", name="Me")

    async def list_posts(self, page, profile_url, limit=10):
        return [Post(url=POST, id="7000000000000000001", text="Video của tôi", author="me")]

    async def search_posts(self, page, keyword, limit=10):
        return [
            Post(url="https://www.tiktok.com/@a/video/7100000000000000001", id="71", text=f"{keyword} review", author="a"),
            Post(url="https://www.tiktok.com/@me/video/7100000000000000002", id="72", text=f"{keyword} của tôi", author="me"),
        ]

    async def read_comments(self, page, post_url, limit=30, own_handle=""):
        self.reads += 1
        self.limits.append(limit)
        return [Comment(**{**c.to_dict(), "mine": c.author_id == own_handle}) for c in self.comments]

    async def describe_post(self, page, post_url):
        self.described = getattr(self, "described", 0) + 1
        return "mô tả"

    async def open_post_text(self, page):
        return "chữ của bài đang mở"

    async def send(self, page, post_url, text, *, reply_to=None, on_submit=None):
        if self.raise_on_send and not self.submit_before_raise:
            raise self.raise_on_send
        on_submit()
        if self.raise_on_send:
            raise self.raise_on_send
        self.sent.append((post_url, text, reply_to.id if reply_to else None))
        return self.outcome


class FakeBrowser:
    def __init__(self, adapter):
        self.adapter = adapter
        self.busy = False
        self.calls = 0

    def __call__(self, profile_id, platform, operation, **_):
        self.calls += 1
        if self.busy:
            raise ProfileBusy("bận")
        return asyncio.run(operation(self.adapter, None))


@pytest.fixture
def env(tmp_path):
    clock = Clock()
    adapter = FakeAdapter()
    browser = FakeBrowser(adapter)
    ai_calls = []

    def ai(**kwargs):
        ai_calls.append(kwargs)
        return f"Cảm ơn {kwargs['comment_author'] or 'bạn'} đã ghé xem nhé"

    service = CommentService(
        CommentStore(tmp_path / "comments.json"),
        profiles=Profiles(),
        browser=browser,
        ai=ai,
        clock=clock,
        rng=random.Random(7),
    )
    service.read_gap = service.read_rest = (0.0, 0.0)
    return service, clock, adapter, browser, ai_calls


def reply_rule(service, **extra):
    payload = {
        "profile_id": "5",
        "platform": "tiktok",
        "mode": "auto_reply",
        "target": "own_posts",
        "compose": "ai_fallback",
        "templates": ["{Cảm ơn|Thanks} {nick} nha"],
        **extra,
    }
    return service.save_rule(payload)


def tasks(service):
    return service.overview()["tasks"]


# -- rules ------------------------------------------------------------------------------------------------------------
def test_rule_validation(env):
    service, *_ = env
    with pytest.raises(ValueError):
        service.save_rule({"profile_id": "9", "platform": "tiktok"})  # unknown profile
    with pytest.raises(ValueError):
        service.save_rule({"profile_id": "5", "platform": "tiktok", "mode": "auto_reply", "target": "keyword"})
    with pytest.raises(ValueError):
        service.save_rule({"profile_id": "5", "platform": "tiktok", "mode": "auto_comment", "target": "keyword"})
    with pytest.raises(ValueError):
        service.save_rule({"profile_id": "5", "platform": "tiktok", "target": "urls", "post_urls": ["https://evil.com/video/1"]})
    with pytest.raises(ValueError):
        service.save_rule({"profile_id": "5", "platform": "tiktok", "compose": "template", "templates": []})
    with pytest.raises(ValueError):
        service.save_rule({"profile_id": "5", "platform": "tiktok", "match_mode": "regex", "include": ["(bad"]})
    rule = reply_rule(service, daily_cap=10_000, interval_minutes=1)
    assert rule["daily_cap"] == 200 and rule["interval_minutes"] == 10
    assert rule["enabled"] is False and rule["require_review"] is True


def test_reply_rule_skips_own_short_and_reply_comments_and_writes_drafts(env):
    service, clock, adapter, browser, ai_calls = env
    rule = reply_rule(service, min_length=3, scope="top_only")
    result = service.run_rule(rule["id"])
    assert result["created"] == 1
    [task] = tasks(service)
    assert task["status"] == "draft" and task["target_comment"]["id"] == "c1"
    assert task["content"] == "Cảm ơn An đã ghé xem nhé" and task["source"] == "ai"
    summary = service.overview()["rules"][0]["last_result"]
    assert "của chính mình 1" in summary and "quá ngắn 1" in summary and "phạm vi 1" in summary
    # The second run finds the same comments and makes nothing new; own account is cached.
    assert service.run_rule(rule["id"])["created"] == 0
    assert adapter.own_calls == 1


def test_one_post_that_will_not_open_does_not_sink_the_run(env):
    service, clock, adapter, browser, _ = env
    other = "https://www.tiktok.com/@me/video/7000000000000000009"

    async def two_posts(page, profile_url, limit=10):
        return [Post(url=other, id="9", author="me"), Post(url=POST, id="7000000000000000001", author="me")]

    real_read = adapter.read_comments

    async def flaky_read(page, post_url, limit=30, own_handle=""):
        if post_url == other:
            raise TimeoutError("Locator.scroll_into_view_if_needed: Timeout 5000ms exceeded")
        return await real_read(page, post_url, limit, own_handle)

    adapter.list_posts, adapter.read_comments = two_posts, flaky_read
    rule = reply_rule(service, min_length=3, scope="top_only")
    assert service.run_rule(rule["id"])["created"] == 1  # the other post was still read
    assert not service.overview()["rules"][0].get("last_error")

    async def always_fails(page, post_url, limit=30, own_handle=""):
        raise TimeoutError("trang không mở")

    adapter.read_comments = always_fails
    try:
        service.run_rule(rule["id"])
    except Exception:  # noqa: BLE001 - only the error kept on the rule matters here
        pass
    assert "trang không mở" in service.overview()["rules"][0]["last_error"]


def test_ai_failure_falls_back_to_templates_and_stops_asking(env, tmp_path):
    service, clock, adapter, browser, _ = env
    calls = []

    def broken(**kwargs):
        calls.append(1)
        raise comment_ai.AiCommentError("Chưa cấu hình API AI", fatal=True)

    service._ai = broken
    adapter.comments = [Comment(id=f"k{i}", post_url=POST, text=f"Hay {i}", author=f"U{i}", author_id=f"u{i}") for i in range(4)]
    rule = reply_rule(service)
    service.run_rule(rule["id"])
    made = tasks(service)
    assert len(made) == 4 and len(calls) == 1
    assert all(task["source"] == "ai_fallback" and task["content"] for task in made)
    assert service.overview()["rules"][0]["last_error"].startswith("AI lỗi")


def test_ai_only_without_ai_leaves_empty_drafts_that_cannot_send(env):
    service, *_ = env

    def broken(**kwargs):
        raise comment_ai.AiCommentError("timeout")

    service._ai = broken
    rule = reply_rule(service, compose="ai", templates=[], require_review=False)
    service.run_rule(rule["id"])
    [task] = [t for t in tasks(service) if t["target_comment"]["id"] == "c1"]
    assert task["status"] == "draft" and task["content"] == ""
    assert service.approve([task["id"]]) == 0


def test_daily_cap_and_max_per_run(env):
    service, clock, adapter, *_ = env
    adapter.comments = [Comment(id=f"k{i}", post_url=POST, text=f"Hay {i}", author="U", author_id=f"u{i}") for i in range(10)]
    rule = reply_rule(service, max_per_run=3, daily_cap=5)
    assert service.run_rule(rule["id"])["created"] == 3
    assert service.run_rule(rule["id"])["created"] == 2
    result = service.run_rule(rule["id"])
    assert result["created"] == 0 and "đủ giới hạn" in result["summary"]


def test_auto_comment_by_keyword_skips_own_posts_and_dedups_per_post(env):
    service, clock, adapter, *_ = env
    rule = service.save_rule(
        {"profile_id": "5", "platform": "tiktok", "mode": "auto_comment", "target": "keyword", "keywords": ["mèo"], "compose": "ai"}
    )
    assert service.run_rule(rule["id"])["created"] == 1
    [task] = tasks(service)
    assert task["kind"] == "comment" and task["post_url"].endswith("7100000000000000001")
    # A second rule on the same account cannot comment on the same post again.
    other = service.save_rule({**rule, "id": "", "name": "copy"})
    assert service.run_rule(other["id"])["created"] == 0


def test_preview_saves_nothing(env):
    service, *_ = env
    preview = service.preview_rule({"profile_id": "5", "platform": "tiktok", "mode": "auto_reply", "target": "own_posts", "templates": ["Hi {nick}"]})
    assert preview["items"] and preview["own"]["handle"] == "me"
    assert tasks(service) == [] and service.overview()["rules"] == []


# -- comments already under the post, and voices ---------------------------------------------------------------------
def keyword_rule(service, **extra):
    return service.save_rule(
        {"profile_id": "5", "platform": "tiktok", "mode": "auto_comment", "target": "keyword", "keywords": ["mèo"], "compose": "ai", **extra}
    )


def test_auto_comment_reads_the_comments_under_the_post_first(env):
    service, clock, adapter, browser, ai_calls = env
    rule = keyword_rule(service, ai_style="npc")
    assert service.run_rule(rule["id"])["created"] == 1
    # Of the two posts found, only the one that gets a comment is opened (the other is the account's own).
    assert adapter.reads == 1 and adapter.limits == [15]
    [call] = ai_calls
    assert call["thread"] == ["Giá bao nhiêu vậy?", "ok", "Trả lời: hay"]  # not the account's own comment
    assert call["style_id"] == "npc"
    [task] = tasks(service)
    assert task["voice"] == "npc" and task["context_count"] == 3
    service.run_rule(rule["id"])
    assert adapter.reads == 1  # the post is done: not opened again


@pytest.mark.parametrize("extra", [{"read_context": False}, {"compose": "template", "templates": ["Hay quá"]}])
def test_no_post_is_opened_when_the_comments_are_not_wanted(env, extra):
    service, clock, adapter, browser, ai_calls = env
    rule = keyword_rule(service, **extra)
    assert service.run_rule(rule["id"])["created"] == 1
    assert adapter.reads == 0 and not any(call["thread"] for call in ai_calls)
    assert tasks(service)[0]["context_count"] == 0


def test_a_template_goes_under_a_link_whose_text_is_unknown(env):
    service, clock, adapter, browser, ai_calls = env
    url = "https://www.tiktok.com/@a/video/7100000000000000001"
    rule = keyword_rule(service, target="urls", post_urls=[url], compose="template", templates=["Hay quá"], min_length=2)
    assert service.run_rule(rule["id"])["created"] == 1
    assert not getattr(adapter, "described", 0)  # nothing asks for the text, so the post is not opened for it


@pytest.mark.parametrize("words, created", [({"include": ["mô tả"]}, 1), ({"include": ["phở"]}, 0), ({"exclude": ["mô tả"]}, 0)])
def test_the_word_filter_reads_a_text_that_is_unknown(env, words, created):
    service, clock, adapter, browser, ai_calls = env
    url = "https://www.tiktok.com/@a/video/7100000000000000001"
    rule = keyword_rule(service, target="urls", post_urls=[url], compose="template", templates=["Hay quá"], match_mode="any", **words)
    assert service.run_rule(rule["id"])["created"] == created
    assert adapter.described == 1


def test_post_text_and_comments_come_from_one_page_load(env):
    service, clock, adapter, browser, ai_calls = env
    url = "https://www.tiktok.com/@a/video/7100000000000000001"
    rule = keyword_rule(service, target="urls", post_urls=[url])
    service.run_rule(rule["id"])
    assert adapter.reads == 1 and not getattr(adapter, "described", 0)
    assert ai_calls[0]["post_text"] == "chữ của bài đang mở" and ai_calls[0]["thread"]


def test_a_post_whose_comments_will_not_open_is_still_commented(env):
    service, clock, adapter, browser, ai_calls = env

    async def closed(page, post_url, limit=30, own_handle=""):
        raise CommentUnavailable("đã tắt bình luận")

    adapter.read_comments = closed
    url = "https://www.tiktok.com/@a/video/7100000000000000001"
    rule = keyword_rule(service, target="urls", post_urls=[url])
    assert service.run_rule(rule["id"])["created"] == 1
    assert ai_calls[0]["thread"] == [] and ai_calls[0]["post_text"] == "mô tả"


def test_captcha_while_reading_the_comments_stops_the_account(env):
    service, clock, adapter, *_ = env

    async def captcha(page, post_url, limit=30, own_handle=""):
        raise CommentBlocked("captcha", "CAPTCHA")

    adapter.read_comments = captcha
    rule = keyword_rule(service)
    with pytest.raises(CommentBlocked):
        service.run_rule(rule["id"])
    assert "5:tiktok" in service.store.read(lambda d: d["blocks"]) and tasks(service) == []


def test_reply_gets_the_other_comments_of_its_post_without_opening_more(env):
    service, clock, adapter, browser, ai_calls = env
    rule = reply_rule(service, min_length=3, scope="top_only")
    service.run_rule(rule["id"])
    assert adapter.reads == 1
    assert ai_calls[0]["comment_text"] == "Giá bao nhiêu vậy?"
    assert ai_calls[0]["thread"] == ["ok", "Trả lời: hay"]  # neither the comment being answered nor our own


def test_every_voice_of_a_rule_takes_its_turn(env):
    service, clock, adapter, browser, ai_calls = env
    adapter.comments = [Comment(id=f"k{i}", post_url=POST, text=f"Hay {i}", author=f"U{i}", author_id=f"u{i}") for i in range(6)]
    rule = reply_rule(service, ai_styles=["funny", "npc", "toxic", "bịa"], max_per_run=6)
    assert rule["ai_styles"] == ["funny", "npc", "toxic"] and rule["ai_style"] == "funny"
    service.run_rule(rule["id"])
    used = [call["style_id"] for call in ai_calls]
    assert set(used[:3]) == set(used[3:]) == {"funny", "npc", "toxic"}


def test_a_rule_from_an_older_version_still_runs(env):
    service, clock, adapter, browser, ai_calls = env
    rule = keyword_rule(service, ai_style="playful")

    def age(data):
        for key in ("ai_styles", "read_context", "language"):
            data["rules"][rule["id"]].pop(key)

    service.store.update(age)
    assert service.run_rule(rule["id"])["created"] == 1
    assert ai_calls[0]["style_id"] == "playful" and ai_calls[0]["thread"] and ai_calls[0]["language"] == "vi"


def test_a_length_limit_stored_by_an_older_version_no_longer_counts(env):
    service, clock, adapter, browser, ai_calls = env
    rule = reply_rule(service, min_length=3, scope="top_only")
    assert "max_chars" not in rule
    service.store.update(lambda data: data["rules"][rule["id"]].update(max_chars=10))
    service.run_rule(rule["id"])
    assert not ai_calls[0].get("max_chars")  # the voice decides
    [task] = tasks(service)
    assert len(task["content"]) > 10
    service.approve([task["id"]])
    clock.now += 3600
    assert service.tick() is True
    assert adapter.sent == [(POST, task["content"], "c1")]


def test_a_stored_language_voice_becomes_the_rules_language(env):
    service, clock, adapter, browser, ai_calls = env
    rule = keyword_rule(service, ai_styles=["toxic"])
    assert rule["language"] == "vi"

    def age(data):
        stored = data["rules"][rule["id"]]
        stored.update(ai_style="global", ai_styles=["global", "toxic"])
        stored.pop("language")

    service.store.update(age)
    [shown] = service.overview()["rules"]
    assert shown["ai_styles"] == ["toxic"] and shown["ai_style"] == "toxic" and shown["language"] == "post"
    service.run_rule(rule["id"])
    assert ai_calls[0]["style_id"] == "toxic" and ai_calls[0]["language"] == "post"


def test_an_ai_that_copies_a_comment_is_asked_again_then_dropped(env):
    service, clock, adapter, *_ = env
    copied = "Con mèo này đúng là chúa tể vùng bếp"
    adapter.comments = [Comment(id="c1", post_url=POST, text=copied, author="An", author_id="an")]
    calls = []

    def ai(**kwargs):
        calls.append(kwargs)
        return copied if len(calls) == 1 else "Bếp này có chủ mới rồi"

    service._ai = ai
    service.run_rule(keyword_rule(service)["id"])
    assert tasks(service)[0]["content"] == "Bếp này có chủ mới rồi"
    assert calls[1]["recent"][-1] == copied

    service._ai = lambda **kwargs: copied
    preview = service.preview_rule({**keyword_rule(service), "id": "", "keywords": ["chó"], "target": "urls", "post_urls": ["https://www.tiktok.com/@b/video/7100000000000000009"]})
    [item] = preview["items"]
    assert item["content"] == "" and "chép lại" in item["ai_error"] and item["thread"] == [copied]


# -- sending ---------------------------------------------------------------------------------------------------------
def approved_task(service, clock):
    rule = reply_rule(service)
    service.run_rule(rule["id"])
    task = [t for t in tasks(service) if t["target_comment"]["id"] == "c1"][0]
    service.approve([task["id"]])
    clock.now += 3600
    return rule, task


def test_approved_task_is_sent_and_done(env):
    service, clock, adapter, *_ = env
    rule, task = approved_task(service, clock)
    assert service.tick() is True
    done = service.store.read(lambda d: d["tasks"][task["id"]])
    assert done["status"] == "done" and done["result"]["comment_id"] == "new1"
    assert adapter.sent == [(POST, task["content"], "c1")]
    assert service.tick() is False


def test_gap_between_two_comments_of_one_account(env):
    service, clock, adapter, *_ = env
    adapter.comments = adapter.comments[:2]
    rule = reply_rule(service)
    service.run_rule(rule["id"])
    ids = [t["id"] for t in tasks(service)]
    service.approve(ids)
    clock.now += 3600
    service.tick()
    assert len(adapter.sent) == 1
    service.send_now(ids[1]) if service.store.read(lambda d: d["tasks"][ids[1]]["status"]) == "pending" else None
    service.tick()  # due but too close to the first: pushed back, not sent
    assert len(adapter.sent) == 1
    clock.now += 300
    service.tick()
    assert len(adapter.sent) == 2


def test_hourly_and_daily_account_caps(env):
    service, clock, adapter, *_ = env
    service.update_settings({"account_hourly_cap": 1, "min_gap_seconds": 30})
    adapter.comments = adapter.comments[:2]
    rule = reply_rule(service)
    service.run_rule(rule["id"])
    ids = [t["id"] for t in tasks(service)]
    service.approve(ids)
    clock.now += 3600
    service.tick()
    clock.now += 120
    for task_id in ids:
        if service.store.read(lambda d: d["tasks"][task_id]["status"]) == "pending":
            service.send_now(task_id)
            service.tick()
            waiting = service.store.read(lambda d: d["tasks"][task_id])
            assert waiting["status"] == "pending" and "1 giờ" in waiting["error"]
    assert len(adapter.sent) == 1


def test_send_now_goes_out_in_the_quiet_hours(env):
    service, clock, adapter, *_ = env
    rule, task = approved_task(service, clock)
    clock.now = datetime(2026, 12, 22, 2, 0, 0).timestamp()
    assert service.tick() is False
    assert service.send_now(task["id"])["notice"] == "Đang gửi."
    assert service.tick() is True
    assert len(adapter.sent) == 1


def test_send_now_says_what_it_waits_for_and_until_when(env):
    service, clock, adapter, *_ = env
    adapter.comments = adapter.comments[:2]
    rule = reply_rule(service)
    service.run_rule(rule["id"])
    ids = [t["id"] for t in tasks(service)]
    first = service.send_now(ids[0])
    assert first["notice"] == "Đang gửi."
    service.tick()
    waiting = service.send_now(ids[1])
    assert "90 giây" in waiting["notice"] and "Sẽ tự gửi lúc" in waiting["notice"]
    assert waiting["status"] == "pending" and waiting["error"]
    service.tick()
    assert len(adapter.sent) == 1
    clock.now += 200
    service.tick()
    assert len(adapter.sent) == 2


def test_send_now_with_a_blocked_account_or_comments_off_says_so(env):
    service, clock, adapter, *_ = env
    rule, task = approved_task(service, clock)
    key = f"{task['profile_id']}:{task['platform']}"
    service.store.update(lambda d: d["blocks"].update({key: {"kind": "login", "message": "Chưa đăng nhập.", "at": "", "until": ""}}))
    assert "Tiếp tục" in service.send_now(task["id"])["notice"]
    service.update_settings({"enabled": False})
    with pytest.raises(RuntimeError, match="đang tắt"):
        service.send_now(task["id"])
    assert adapter.sent == []


def test_quiet_hours_hold_sending(env):
    service, clock, adapter, *_ = env
    rule, task = approved_task(service, clock)
    clock.now = datetime(2026, 12, 22, 2, 0, 0).timestamp()
    assert service.tick() is False
    assert adapter.sent == []
    assert in_quiet_hours(clock.now, 23, 7) and not in_quiet_hours(NOON, 23, 7)
    assert datetime.fromtimestamp(quiet_end_after(clock.now, 23, 7)).hour == 7
    assert not in_quiet_hours(clock.now, 5, 5)


def test_uncertain_is_never_retried_automatically(env):
    service, clock, adapter, *_ = env
    adapter.outcome = SendOutcome("uncertain", error="no answer")
    rule, task = approved_task(service, clock)
    service.tick()
    state = service.store.read(lambda d: d["tasks"][task["id"]])
    assert state["status"] == "uncertain"
    clock.now += 7200
    assert service.tick() is False and len(adapter.sent) == 1
    with pytest.raises(RuntimeError):
        service.retry(task["id"])
    assert service.retry(task["id"], checked=True)["status"] == "pending"
    assert service.mark_done is not None


def test_error_after_submit_is_uncertain_before_submit_is_retried(env):
    service, clock, adapter, *_ = env
    adapter.raise_on_send = TimeoutError("page timeout")
    adapter.submit_before_raise = True
    rule, task = approved_task(service, clock)
    service.tick()
    assert service.store.read(lambda d: d["tasks"][task["id"]]["status"]) == "uncertain"

    adapter.submit_before_raise = False
    adapter.comments = [Comment(id="z1", post_url=POST, text="Hay lắm", author="Z", author_id="z")]
    service.run_rule(rule["id"])
    other = [t for t in tasks(service) if t["target_comment"]["id"] == "z1"][0]
    service.approve([other["id"]])
    clock.now += 3600
    service.tick()
    retry = service.store.read(lambda d: d["tasks"][other["id"]])
    assert retry["status"] == "pending" and "thử lại" in retry["error"]
    clock.now += 600
    service.tick()
    assert service.store.read(lambda d: d["tasks"][other["id"]]["status"]) == "failed"


def test_captcha_rests_the_account_longer_each_time_then_tries_again(env):
    from core import account_alerts

    service, clock, adapter, *_ = env
    notices = []
    service._notify = lambda title, text: notices.append((title, text))
    adapter.raise_on_send = CommentBlocked("captcha", "CAPTCHA")
    rule, task = approved_task(service, clock)
    service.tick()
    state = service.store.read(lambda d: d)
    assert state["tasks"][task["id"]]["status"] == "pending"
    block = state["blocks"]["5:tiktok"]
    assert block["until"] and block["level"] == 1 and "nghỉ đến" in block["message"]
    assert notices and "gặp CAPTCHA" in notices[-1][0] and "nghỉ đến" in notices[-1][1]
    assert service.alerts()["stopped"][0]["kind"] == "captcha"
    clock.now += 20 * 60
    assert service.tick() is False  # resting: 30 minutes for the first CAPTCHA
    clock.now += 11 * 60
    assert service.tick() is False  # time alone does not prove that the challenge is resolved
    assert account_alerts.ALERTS.verify("5", "tiktok", account_alerts.verification_hold("5", "tiktok"))
    service.account_verified("5", "tiktok")
    service.tick()  # the account was checked and later meets a new CAPTCHA
    second = service.store.read(lambda d: d["blocks"]["5:tiktok"])
    assert second["level"] == 2 and service._now() + 7000 < datetime.fromisoformat(second["until"]).timestamp()
    # A verified sign-in lets the first task go; three calm runs forget the past CAPTCHAs.
    adapter.raise_on_send = None
    assert account_alerts.ALERTS.verify("5", "tiktok", account_alerts.verification_hold("5", "tiktok"))
    service.account_verified("5", "tiktok")
    service.tick()
    assert service.store.read(lambda d: d["tasks"][task["id"]]["status"]) == "done"
    for _ in range(3):
        clock.now += 3600
        service.run_rule(rule["id"])
    assert "5:tiktok" not in service.store.read(lambda d: d["risk"])
    assert service.alerts() == {"attention": None, "stopped": []}


def test_sign_in_block_waits_for_resume(env):
    from core import account_alerts

    service, clock, adapter, *_ = env
    adapter.raise_on_send = CommentBlocked("login", "Hết phiên")
    rule, task = approved_task(service, clock)
    service.tick()
    assert service.store.read(lambda d: d["blocks"]["5:tiktok"]["until"]) == ""
    clock.now += 3 * 86400
    assert service.tick() is False
    adapter.raise_on_send = None
    service.resume_account("5", "tiktok")
    assert service.tick() is False
    assert account_alerts.ALERTS.verify("5", "tiktok", account_alerts.verification_hold("5", "tiktok"))
    service.account_verified("5", "tiktok")
    service.tick()
    assert service.store.read(lambda d: d["tasks"][task["id"]]["status"]) == "done"


def test_captchas_on_two_accounts_of_one_network_rest_the_whole_network(env):
    service, clock, *_ = env
    reply_rule(service)
    reply_rule(service, profile_id="6")
    service._block("5", "tiktok", CommentBlocked("captcha", "CAPTCHA"))
    clock.now += 300
    service._block("6", "tiktok", CommentBlocked("captcha", "CAPTCHA"))
    blocks = service.store.read(lambda d: d["blocks"])
    assert blocks["5:tiktok"]["kind"] == "network"
    assert datetime.fromisoformat(blocks["5:tiktok"]["until"]).timestamp() >= clock.now + 7000
    assert blocks["6:tiktok"]["kind"] == "captcha"


def test_long_stretch_of_work_earns_a_rest(env):
    service, clock, adapter, *_ = env
    rule, task = approved_task(service, clock)
    service._after_browser("5", "tiktok", loads=15)
    account = service.overview()["accounts"][0]
    assert account["rest_until"]
    assert service.tick() is False
    clock.now += 300
    assert service.tick() is True


def test_posts_without_new_comments_are_not_opened(env):
    service, clock, adapter, *_ = env
    count = {"value": 4}

    async def posts(page, profile_url, limit=10):
        return [Post(url=POST, id="7000000000000000001", author="me", comments=count["value"])]

    adapter.list_posts = posts
    rule = reply_rule(service, max_per_run=1)
    service.run_rule(rule["id"])
    assert adapter.reads == 1
    # Two comments were left over by the limit of one per run: the post is read again.
    clock.now += 1800
    service.run_rule(rule["id"])
    assert adapter.reads == 2
    service.run_rule(rule["id"])
    assert adapter.reads == 3
    clock.now += 1800
    summary = service.run_rule(rule["id"])["summary"]
    assert adapter.reads == 3 and "1 bài chưa có bình luận mới" in summary
    count["value"] = 5
    service.run_rule(rule["id"])
    assert adapter.reads == 4
    clock.now += 3 * 3600 + 60  # even an unchanged count is read in full every few hours
    service.run_rule(rule["id"])
    assert adapter.reads == 5
    # A preview always reads.
    service.preview_rule({**rule})
    assert adapter.reads == 6


def test_unavailable_post_fails_without_retry_and_three_failures_pause_rule(env):
    service, clock, adapter, *_ = env
    adapter.raise_on_send = CommentUnavailable("comments off")
    rule, task = approved_task(service, clock)
    service.tick()
    assert service.store.read(lambda d: d["tasks"][task["id"]]["status"]) == "failed"
    adapter.raise_on_send = None
    adapter.outcome = SendOutcome("failed", error="rejected")
    adapter.comments = [Comment(id=f"f{i}", post_url=POST, text="Hay", author="F", author_id=f"f{i}") for i in range(3)]
    service.run_rule(rule["id"])
    ids = [t["id"] for t in tasks(service) if t["status"] == "draft"]
    service.approve(ids)
    for _ in range(3):
        clock.now += 3600
        service.tick()
    assert service.overview()["rules"][0]["paused_reason"].startswith("Tạm dừng")


def test_busy_profile_defers_without_counting_an_attempt(env):
    service, clock, adapter, browser, _ = env
    rule, task = approved_task(service, clock)
    browser.busy = True
    service.tick()
    state = service.store.read(lambda d: d["tasks"][task["id"]])
    assert state["status"] == "pending" and state["attempts"] == 0 and "bận" in state["error"]


def test_recover_after_crash(env, tmp_path):
    service, clock, *_ = env
    rule, task = approved_task(service, clock)

    def crash(data):
        data["tasks"][task["id"]].update(status="sending", submitted=True)

    service.store.update(crash)
    fresh = CommentService(CommentStore(tmp_path / "comments.json"), profiles=Profiles(), browser=lambda *a, **k: None, clock=clock)
    assert fresh.recover() == 1
    assert fresh.store.read(lambda d: d["tasks"][task["id"]]["status"]) == "uncertain"


def test_manual_task_dedups_and_validates(env):
    service, clock, adapter, *_ = env
    with pytest.raises(ValueError):
        service.create_task({"profile_id": "5", "platform": "tiktok", "post_url": "https://evil.com/x", "content": "hi"})
    with pytest.raises(ValueError):
        service.create_task({"profile_id": "5", "platform": "tiktok", "post_url": POST, "content": "x" * 200})
    service.create_task({"profile_id": "5", "platform": "tiktok", "post_url": POST, "content": "Video hay"})
    with pytest.raises(RuntimeError):
        service.create_task({"profile_id": "5", "platform": "tiktok", "post_url": POST, "content": "Lần hai"})
    service.create_task({"profile_id": "5", "platform": "tiktok", "post_url": POST, "content": "Trả lời", "target_comment": {"id": "c1", "text": "Giá?"}})
    service.tick()
    assert adapter.sent and adapter.sent[0][1] == "Video hay"


def test_damaged_file_is_set_aside(tmp_path):
    path = tmp_path / "comments.json"
    path.write_text("{broken", encoding="utf-8")
    store = CommentStore(path)
    assert store.read(lambda d: d["rules"]) == {}
    store.update(lambda d: d["settings"].update(enabled=False))
    assert json.loads(path.read_text(encoding="utf-8"))["settings"]["enabled"] is False
    assert list(tmp_path.glob("comments.broken-*.json"))


def test_store_rolls_back_a_failed_write(tmp_path):
    store = CommentStore(tmp_path / "c.json")
    store.update(lambda d: d["rules"].update(a={"id": "a"}))

    def bad(data):
        data["rules"].clear()
        raise ValueError("no")

    with pytest.raises(ValueError):
        store.update(bad)
    assert store.read(lambda d: list(d["rules"])) == ["a"]


def test_reply_rule_reads_every_comment_from_one_page_when_the_platform_has_one(env):
    service, clock, adapter, *_ = env
    other = "https://www.tiktok.com/@me/video/7000000000000000002"
    old = "https://www.tiktok.com/@me/video/7000000000000000003"
    calls = {"all": 0, "list": 0}

    def row(url, vid, created, cid, author):
        return (Post(url=url, id=vid, author="me", created_at=created), Comment(id=cid, post_url=url, text="Hay quá bạn ơi", author=author, author_id=author))

    async def read_all(page, own_handle, limit=200):
        calls["all"] += 1
        assert own_handle == "me"
        return [row(POST, "7000000000000000001", 300, "a1", "an"), row(other, "7000000000000000002", 200, "b1", "binh"), row(old, "7000000000000000003", 100, "c1", "chi")]

    async def no_list(page, profile_url, limit=10):
        calls["list"] += 1
        return []

    adapter.read_all_comments, adapter.list_posts = read_all, no_list
    rule = reply_rule(service, recent_posts=2)
    result = service.run_rule(rule["id"])
    assert result["created"] == 2 and calls == {"all": 1, "list": 0} and adapter.reads == 0
    assert {t["post_url"] for t in tasks(service)} == {POST, other}  # the oldest video is outside "2 newest"
    assert {t["target_comment"]["post_url"] for t in tasks(service)} == {POST, other}


@pytest.mark.parametrize("failure", [NotSupported("no studio"), TimeoutError("page changed")])
def test_reply_rule_falls_back_to_reading_post_by_post(env, failure):
    service, clock, adapter, *_ = env

    async def broken(page, own_handle, limit=200):
        raise failure

    adapter.read_all_comments = broken
    rule = reply_rule(service, min_length=3, scope="top_only")
    assert service.run_rule(rule["id"])["created"] == 1 and adapter.reads == 1


def test_captcha_on_the_one_page_list_stops_the_account(env):
    service, clock, adapter, *_ = env

    async def captcha(page, own_handle, limit=200):
        raise CommentBlocked("captcha", "CAPTCHA")

    adapter.read_all_comments = captcha
    rule = reply_rule(service)
    with pytest.raises(CommentBlocked):
        service.run_rule(rule["id"])
    assert adapter.reads == 0 and "5:tiktok" in service.store.read(lambda d: d["blocks"])


# -- first comment after posting -------------------------------------------------------------------------------------
def test_first_comment_waits_its_delay_then_goes_out(env):
    service, clock, adapter, *_ = env
    url = "https://www.youtube.com/shorts/abcdefghijk"
    task = service.queue_first_comment(
        profile_id="5", platform="youtube", post_url=url, content="🛒 Link: https://s.shopee.vn/abc", delay_seconds=120
    )
    assert task["source"] == "first_comment" and task["status"] == "pending" and task["target_comment"] is None
    assert service.tick() is False  # not due yet
    clock.now += 121
    assert service.tick() is True
    assert adapter.sent == [(task["post_url"], "🛒 Link: https://s.shopee.vn/abc", None)]


def test_first_comment_once_per_post(env):
    service, *_ = env
    url = "https://x.com/someone/status/1234567890"
    assert service.queue_first_comment(profile_id="5", platform="x", post_url=url, content="Xem thêm nha", delay_seconds=0)
    assert service.queue_first_comment(profile_id="5", platform="x", post_url=url, content="Câu khác nha", delay_seconds=0) is None
    assert len(tasks(service)) == 1


def test_first_comment_too_long_is_refused(env):
    service, *_ = env
    with pytest.raises(ValueError):
        service.queue_first_comment(profile_id="5", platform="x", post_url="https://x.com/a/status/1", content="a" * 400, delay_seconds=0)
