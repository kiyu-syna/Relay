import pytest

from profile_automation.commenters import adapter_for
from profile_automation.commenters.base import normalize_post_url, relative_to_unix, same_text
from profile_automation.commenters.facebook import comment_id_from_href, created_comment_id
from profile_automation.commenters.instagram import _comment_answer, fix_reply_variables, post_code
from profile_automation.commenters.tiktok import parse_comment_list, parse_item_list, video_id
from profile_automation.commenters.x import status_parts
from profile_automation.commenters.youtube import comment_id_from, video_id as yt_video_id, watch_url


def test_urls_must_stay_on_the_platform():
    assert normalize_post_url("tiktok", "tiktok.com/@a/video/1#x") == "https://tiktok.com/@a/video/1"
    assert normalize_post_url("youtube", "https://m.youtube.com/watch?v=abc") == "https://m.youtube.com/watch?v=abc"
    for platform, url in [
        ("tiktok", "https://tiktok.com.evil.io/@a/video/1"),
        ("facebook", "javascript:alert(1)"),
        ("x", "https://user:pw@x.com/a/status/1"),
        ("instagram", "https://instagram.com:8443/p/abc"),
        ("youtube", ""),
    ]:
        with pytest.raises(ValueError):
            normalize_post_url(platform, url)


def test_every_platform_has_an_adapter():
    for platform in ("tiktok", "youtube", "facebook", "instagram", "x"):
        assert adapter_for(platform).platform == platform
    with pytest.raises(ValueError):
        adapter_for("myspace")


def test_relative_times():
    now = 1_000_000
    assert relative_to_unix("3 ngày trước", now) == now - 3 * 86400
    assert relative_to_unix("2 hours ago", now) == now - 7200
    assert relative_to_unix("5w", now) == now - 5 * 7 * 86400
    assert relative_to_unix("vừa xong", now) == now
    assert relative_to_unix("", now) == 0


def test_same_text_is_loose():
    assert same_text("Hay  quá", "hay quá bạn ơi")
    assert not same_text("", "x")


def test_tiktok_parsers():
    payload = {"comments": [
        {"cid": "1", "text": "Hay", "create_time": 5, "user": {"unique_id": "me", "nickname": "Me"}, "reply_id": "0"},
        {"cid": "2", "text": "Giá?", "user": {"unique_id": "an", "nickname": "An"}},
        {"cid": "", "text": "no id"},
    ]}
    rows = parse_comment_list(payload, "https://www.tiktok.com/@me/video/7", "ME")
    assert [(r.id, r.mine, r.is_reply) for r in rows] == [("1", True, False), ("2", False, False)]
    posts = parse_item_list({"itemList": [{"id": "77", "desc": "d", "author": {"uniqueId": "me"}, "createTime": 9}]})
    assert posts[0].url == "https://www.tiktok.com/@me/video/77" and posts[0].created_at == 9
    assert video_id("https://www.tiktok.com/@me/video/7721325367662824756?x=1") == "7721325367662824756"


def test_youtube_helpers():
    assert yt_video_id("https://www.youtube.com/shorts/AbCdEfGhIjK") == "AbCdEfGhIjK"
    assert watch_url("AbCdEfGhIjK", "Ug x") == "https://www.youtube.com/watch?v=AbCdEfGhIjK&lc=Ug%20x"
    assert comment_id_from({"a": [{"b": {"commentId": "UgzX"}}]}) == "UgzX"


def test_facebook_instagram_x_helpers():
    assert comment_id_from_href("https://www.facebook.com/reel/1?comment_id=22&reply_comment_id=33") == ("22", "33")
    assert post_code("https://www.instagram.com/invisiwi_draa/reel/DSabc123/") == "DSabc123"
    ok = _comment_answer({"url": "https://www.instagram.com/api/v1/web/comments/1/add/", "status": 200, "json": {"status": "ok", "id": "9"}})
    assert ok == (True, "9", "")
    assert _comment_answer({"url": "https://www.instagram.com/api/graphql", "status": 200, "json": {"data": {}}}) is None
    assert status_parts("https://x.com/jack/status/2000123?s=1") == ("jack", "2000123")


def test_instagram_graphql_comment_answer():
    answer = {
        "url": "https://www.instagram.com/api/graphql",
        "status": 200,
        "json": {"data": {"xig_comment_create": {"__typename": "XIGCommentCreateMutationSuccessResponse",
                                                  "comment": {"pk": "18123403235595409", "text": "@a Cảm ơn"}}}},
    }
    assert _comment_answer(answer) == (True, "18123403235595409", "")
    failed = {"url": "https://www.instagram.com/api/graphql", "status": 200,
              "json": {"data": {"xig_comment_create": {"__typename": "XIGCommentCreateMutationFailResponse", "message": "spam"}}}}
    assert _comment_answer(failed)[0] is False


def test_instagram_reply_id_keeps_every_digit():
    # The web app sends the parent id as a JS number, rounded past 2^53: the reply would land as a plain comment.
    sent = '{"data":{"comment_text":"@a x","media_id":"4056240458731096124","replied_to_comment_id":18139274740665024}}'
    fixed, named = fix_reply_variables(sent, "18139274740665022")
    assert named and '"replied_to_comment_id":18139274740665022' in fixed
    assert '"media_id":"4056240458731096124"' in fixed
    assert fix_reply_variables('{"data":{"comment_text":"x"}}', "18139274740665022") == ('{"data":{"comment_text":"x"}}', False)
    assert fix_reply_variables(sent, "not-a-number")[1] is False


def test_facebook_created_comment_id_matches_our_text_only():
    payload = {"data": {"comment_create": {"feedback_comment_edge": {"node": {
        "id": "Y29tbWVudDoxXzI=", "body": {"text": "Đoạn này edit nhạc khớp ghê"}}}},
        "parent": {"id": "Y29tbWVudDoxXzE=", "body": {"text": "Đoạn này edit nhạc khớp ghê"}}}}
    assert created_comment_id(payload, "Đoạn này edit", parent_id="Y29tbWVudDoxXzE=") == "Y29tbWVudDoxXzI="
    assert created_comment_id(payload, "Chữ khác") == ""
    assert created_comment_id(None, "x") == ""
