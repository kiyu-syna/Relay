import random
from datetime import datetime

from fastapi.testclient import TestClient

from application.engagement.comment_service import CommentService
from application.engagement.comment_store import CommentStore
from desktop_backend import api as desktop_api
from profile_automation.commenters.base import CommentBlocked


class Profiles:
    def load(self, profile_id):
        if profile_id != "5":
            raise FileNotFoundError(profile_id)
        return {"id": "5", "name": "Jett"}


def make_client(tmp_path, browser=None):
    service = CommentService(
        CommentStore(tmp_path / "comments.json"),
        profiles=Profiles(),
        browser=browser or (lambda *a, **k: None),
        ai=lambda **k: "Hay quá bạn ơi",
        clock=lambda: datetime(2026, 12, 21, 12).timestamp(),
        rng=random.Random(1),
    )
    client = TestClient(desktop_api.create_app("tok", comment_service=service))
    return client, service, {"X-Dyna-Token": "tok"}


def test_every_comment_route_needs_the_token(tmp_path):
    client, _service, _headers = make_client(tmp_path)
    assert client.get("/api/comments").status_code == 401
    assert client.post("/api/comments/tasks", json={}).status_code == 401
    assert client.get("/api/comments", headers={"X-Dyna-Token": "wrong"}).status_code == 401


def test_rule_lifecycle_and_error_codes(tmp_path):
    client, service, headers = make_client(tmp_path)
    overview = client.get("/api/comments", headers=headers).json()
    assert overview["rules"] == [] and overview["settings"]["min_gap_seconds"] == 90

    bad = client.post("/api/comments/rules", headers=headers, json={"profile_id": "5", "platform": "myspace"})
    assert bad.status_code == 400
    rule = client.post(
        "/api/comments/rules",
        headers=headers,
        json={"profile_id": "5", "platform": "youtube", "mode": "auto_reply", "templates": ["Cảm ơn {nick}"]},
    ).json()
    assert rule["enabled"] is False
    assert client.post(f"/api/comments/rules/{rule['id']}/enabled", headers=headers, json={"enabled": True}).json()["enabled"]
    assert client.post("/api/comments/rules/nope/enabled", headers=headers, json={"enabled": True}).status_code == 404
    assert client.post(f"/api/comments/rules/{rule['id']}/delete", headers=headers).status_code == 200


def test_manual_task_routes(tmp_path):
    client, service, headers = make_client(tmp_path)
    body = {"profile_id": "5", "platform": "youtube", "post_url": "https://www.youtube.com/watch?v=abcdefghijk", "content": "Video hay", "send": False}
    task = client.post("/api/comments/tasks", headers=headers, json=body).json()
    assert task["status"] == "draft"
    assert client.post("/api/comments/tasks", headers=headers, json={**body, "post_url": "https://evil.com/watch?v=abcdefghijk"}).status_code == 400
    edited = client.post(f"/api/comments/tasks/{task['id']}/content", headers=headers, json={"content": "Video rất hay"}).json()
    assert edited["content"] == "Video rất hay"
    assert client.post("/api/comments/tasks/approve", headers=headers, json={"ids": [task["id"]]}).json() == {"count": 1}
    assert client.post(f"/api/comments/tasks/{task['id']}/retry", headers=headers, json={}).status_code == 409
    assert client.post("/api/comments/tasks/cancel", headers=headers, json={"ids": [task["id"]]}).json() == {"count": 1}
    assert client.post("/api/comments/tasks/delete", headers=headers, json={"ids": [task["id"]]}).json() == {"count": 1}


def test_blocked_account_reads_return_409_and_are_recorded(tmp_path):
    from core import account_alerts

    def blocked(*args, **kwargs):
        raise CommentBlocked("verification", "X đang yêu cầu xác minh")

    client, service, headers = make_client(tmp_path, browser=blocked)
    response = client.post("/api/comments/posts", headers=headers, json={"profile_id": "5", "platform": "x"})
    assert response.status_code == 409 and "xác minh" in response.json()["detail"]
    accounts = client.get("/api/comments", headers=headers).json()["accounts"]
    assert accounts[0]["block"]["kind"] == "verification"
    resume = {"profile_id": "5", "platform": "x"}
    assert client.post("/api/comments/accounts/resume", headers=headers, json=resume).status_code == 409
    assert account_alerts.ALERTS.verify("5", "x", account_alerts.verification_hold("5", "x"))
    assert client.post("/api/comments/accounts/resume", headers=headers, json=resume).status_code == 200
    assert client.get("/api/comments", headers=headers).json()["accounts"] == []


def test_suggest(tmp_path):
    client, service, headers = make_client(tmp_path)
    response = client.post("/api/comments/suggest", headers=headers, json={"platform": "tiktok", "comment_text": "Hay"})
    assert response.json() == {"content": "Hay quá bạn ơi"}


def test_suggest_passes_the_comments_already_under_the_post(tmp_path):
    client, service, headers = make_client(tmp_path)
    seen = {}
    service._ai = lambda **kwargs: seen.update(kwargs) or "Ừ đúng"
    body = {"platform": "tiktok", "style": "crowd", "language": "vi", "post_text": "Mèo", "thread": ["Cười xỉu", "Mèo nhà ai đấy"]}
    assert client.post("/api/comments/suggest", headers=headers, json=body).json() == {"content": "Ừ đúng"}
    assert seen["thread"] == ["Cười xỉu", "Mèo nhà ai đấy"] and seen["style_id"] == "crowd" and seen["language"] == "vi"


def test_rule_keeps_its_voices_and_context_choice(tmp_path):
    client, service, headers = make_client(tmp_path)
    body = {"profile_id": "5", "platform": "youtube", "mode": "auto_reply", "compose": "ai", "ai_styles": ["npc", "funny"], "language": "post", "read_context": False}
    rule = client.post("/api/comments/rules", headers=headers, json=body).json()
    assert rule["ai_styles"] == ["npc", "funny"] and rule["language"] == "post" and rule["read_context"] is False
