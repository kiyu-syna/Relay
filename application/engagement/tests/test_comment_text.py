import random

import pytest

from application.engagement.comment_text import (
    CommentTextError,
    clean_comment,
    expand_spintax,
    finalize_comment,
    keywords_match,
    normalize_for_compare,
    parse_keywords,
    pick_template,
    render_template,
    trim_to_limit,
    typed_by_hand,
    validate_keywords,
    x_weighted_length,
)


def test_spintax_picks_one_choice_per_group():
    rng = random.Random(1)
    for _ in range(20):
        text = expand_spintax("{Hay|Đỉnh|Tuyệt} quá{!|!!|}", rng)
        assert text.split(" ")[0] in {"Hay", "Đỉnh", "Tuyệt"}
        assert "{" not in text and "|" not in text


def test_placeholders_are_filled_and_unknown_ones_dropped():
    text = render_template("Cảm ơn {nick} nha, {author}", {"nick": "@an\u202enguyen", "author": ""}, random.Random(0))
    assert text == "Cảm ơn annguyen nha,"  # bidi override removed, empty author gives no braces


def test_pick_template_avoids_recent_texts():
    rng = random.Random(3)
    picked = {pick_template(["Hay quá", "Đỉnh thật"], {}, rng, avoid=["Hay quá"]) for _ in range(10)}
    assert picked == {"Đỉnh thật"}


def test_clean_comment_removes_model_wrapping():
    raw = '<think>plan</think>\nBình luận: "Video hay quá bạn ơi"'
    assert clean_comment(raw) == "Video hay quá bạn ơi"
    assert clean_comment("```\nReply: «Chuẩn luôn»\n```") == "Chuẩn luôn"
    assert clean_comment("a\u200bb\x07c") == "abc"


def test_finalize_refuses_links_unless_allowed():
    with pytest.raises(CommentTextError):
        finalize_comment("xem thêm tại https://spam.example", "tiktok")
    with pytest.raises(CommentTextError):
        finalize_comment("ghé shopee.vn/abc nha", "youtube")
    assert finalize_comment("https://a.com", "youtube", allow_links=True) == "https://a.com"


def test_finalize_trims_generated_text_but_refuses_long_manual_text():
    long = "chữ " * 100
    trimmed = finalize_comment(long, "tiktok")
    assert len(trimmed) <= 150 and not trimmed.endswith(" ")
    with pytest.raises(CommentTextError):
        finalize_comment(long, "tiktok", trim=False)
    with pytest.raises(CommentTextError):
        finalize_comment("  ", "facebook")
    with pytest.raises(CommentTextError):
        finalize_comment("hello", "myspace")


def test_x_counts_vietnamese_and_emoji_double():
    assert x_weighted_length("abc") == 3
    assert x_weighted_length("ạ") == 2
    assert x_weighted_length("😀") == 2
    assert x_weighted_length("see https://example.com/very/long/path") == 4 + 23
    assert x_weighted_length(trim_to_limit("ạ" * 300, "x")) <= 280


def test_keyword_modes():
    text = "Giá bao nhiêu vậy shop?"
    assert keywords_match(text, "all", [], [])[0]
    assert keywords_match(text, "any", ["giá", "ship"], [])[0]
    assert not keywords_match(text, "all_terms", ["giá", "ship"], [])[0]
    assert keywords_match(text, "regex", [r"bao\s+nhiêu"], [])[0]
    assert keywords_match(text, "any", ["giá"], ["shop"]) == (False, "excluded")
    assert keywords_match(text, "regex", ["(unclosed"], []) == (False, "filter")


def test_validate_keywords_rejects_bad_regex_and_mode():
    with pytest.raises(CommentTextError):
        validate_keywords("regex", ["(oops"])
    with pytest.raises(CommentTextError):
        validate_keywords("fuzzy", [])
    validate_keywords("regex", [r"\d+"])


def test_parse_keywords_and_compare():
    assert parse_keywords("giá, ship\nGiá;  ship ") == ["giá", "ship", "Giá"]
    assert normalize_for_compare("Hay QUÁ!!") == normalize_for_compare("hay qua")


@pytest.mark.parametrize(
    "written, typed",
    [
        ("Súng vẫn là vua, kỹ năng chỉ để trang trí thôi.", "Súng vẫn là vua, kỹ năng chỉ để trang trí thôi"),
        ("Hay quá. 😭🙏", "Hay quá 😭🙏"),
        ('"Hay quá."', '"Hay quá"'),
        ("真好喝。", "真好喝"),
        ("Knives are bad. Guns are fine.", "Knives are bad. Guns are fine"),
        ("khó nói lắm...", "khó nói lắm..."),
        ("sao vậy?", "sao vậy?"),
        ("bold plan — until they hear it", "bold plan, until they hear it"),
        ("— hay", "hay"),
        ("2020–2027 vẫn thế; chán", "2020-2027 vẫn thế, chán"),
        ("hay đó ;) nha ;)", "hay đó ;) nha ;)"),
        ("crosshair’s on the “floor”", "crosshair's on the \"floor\""),
        ("top 0.01% luôn", "top 0.01% luôn"),
        ("", ""),
    ],
)
def test_ai_text_loses_the_punctuation_nobody_types(written, typed):
    assert typed_by_hand(written) == typed
