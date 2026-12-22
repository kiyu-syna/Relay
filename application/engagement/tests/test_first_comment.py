import random
from unittest import mock

from application.engagement import first_comment
from application.engagement.first_comment import first_comment_problem, normalize_first_comment, pick_text, queue_first_comment


def profile(**settings):
    return {"id": "5", "first_comment": {"enabled": True, "texts": ["Link: https://s.shopee.vn/a"], "delay_minutes": 3, **settings}}


def test_normalize_cleans_and_defaults():
    settings = normalize_first_comment({"enabled": 1, "texts": [" a ", "", "a", "b"], "platforms": ["tiktok", "x", "youtube"], "delay_minutes": "999"})
    assert settings == {"enabled": True, "texts": ["a", "b"], "platforms": ["youtube", "x"], "delay_minutes": 120}
    assert normalize_first_comment(None) == {"enabled": False, "texts": [], "platforms": ["youtube", "facebook", "instagram", "x", "threads"], "delay_minutes": 2}


def test_problem_names_the_platform_a_text_is_too_long_for():
    settings = normalize_first_comment({"enabled": True, "texts": ["ok", "a" * 290], "platforms": ["youtube", "x"]})
    assert "số 2" in first_comment_problem(settings) and "X" in first_comment_problem(settings)
    assert first_comment_problem({**settings, "platforms": ["youtube"]}) == ""
    assert first_comment_problem({**settings, "enabled": False}) == ""
    assert first_comment_problem(normalize_first_comment({"enabled": True})) == ""  # still being filled in


def test_queue_sends_to_the_sink_only_when_it_applies():
    sink = mock.Mock(return_value={"id": "t"})
    first_comment.set_first_comment_sink(sink)
    try:
        assert queue_first_comment(profile(), "youtube", "https://youtu.be/x") == {"id": "t"}
        sink.assert_called_once_with(
            profile_id="5", platform="youtube", post_url="https://youtu.be/x", content="Link: https://s.shopee.vn/a", delay_seconds=180
        )
        sink.reset_mock()
        assert queue_first_comment(profile(), "tiktok", "https://www.tiktok.com/@a/video/1") is None
        assert queue_first_comment(profile(platforms=["x"]), "youtube", "https://youtu.be/x") is None
        assert queue_first_comment(profile(enabled=False), "youtube", "https://youtu.be/x") is None
        assert queue_first_comment(profile(texts=[]), "youtube", "https://youtu.be/x") is None
        assert queue_first_comment(profile(), "youtube", "") is None  # no link of the new post: nothing to comment on
        sink.assert_not_called()
    finally:
        first_comment.set_first_comment_sink(None)


def test_a_failing_sink_never_breaks_the_post():
    first_comment.set_first_comment_sink(mock.Mock(side_effect=ValueError("quá dài")))
    try:
        assert queue_first_comment(profile(), "facebook", "https://www.facebook.com/reel/1") is None
    finally:
        first_comment.set_first_comment_sink(None)


def test_texts_are_picked_at_random():
    rng = random.Random(1)
    picks = {pick_text(["a", "b", "c"], rng) for _ in range(30)}
    assert picks == {"a", "b", "c"}
    assert pick_text([]) == ""
