import json
import unittest

from application.discovery.ranking import (
    Filters,
    block_reason,
    decode_payloads,
    iter_awemes,
    rank,
    to_candidate,
)


NOW = 1_800_000_000


def aweme(aweme_id="7000000000000000001", *, likes=5000, hours=24, followers=1000, desc="", **extra):
    return {
        "aweme_id": aweme_id,
        "desc": desc,
        "create_time": NOW - hours * 3600,
        "statistics": {"digg_count": likes, "comment_count": 10, "share_count": 10, "collect_count": 10},
        "author": {"nickname": "a", "follower_count": followers},
        "video": {"duration": 30_000, "width": 1080, "height": 1920},
        **extra,
    }


def found(*items, keyword="k"):
    return [(keyword, to_candidate(item)) for item in items]


class DecodeTests(unittest.TestCase):
    def test_reads_plain_and_chunked_bodies(self):
        document = json.dumps({"status_code": 0, "data": [{"aweme_info": aweme()}]})
        self.assertEqual(len(list(iter_awemes(decode_payloads(document)))), 1)
        chunked = f"1a2f\r\n{document}\r\n9\r\n{document}\r\n0\r\n"
        self.assertEqual(len(decode_payloads(chunked)), 2)

    def test_empty_or_html_body_has_no_payload(self):
        self.assertEqual(decode_payloads(""), [])
        self.assertEqual(decode_payloads("<html></html>"), [])

    def test_detects_refusals(self):
        self.assertIn("verify_check", block_reason({"search_nil_info": {"search_nil_type": "verify_check"}}))
        self.assertIn("2483", block_reason({"status_code": 2483}))
        self.assertEqual(block_reason({"status_code": 0, "data": []}), "")


class RankTests(unittest.TestCase):
    def test_photo_post_is_not_a_candidate(self):
        self.assertIsNone(to_candidate(aweme(aweme_type=68)))

    def test_small_channel_outranks_big_channel_with_equal_engagement(self):
        ranked, _ = rank(
            found(
                aweme("7000000000000000001", followers=5_000_000),
                aweme("7000000000000000002", followers=500),
            ),
            Filters(),
            now=NOW,
        )
        self.assertEqual(ranked[0].aweme_id, "7000000000000000002")

    def test_faster_video_outranks_older_one(self):
        ranked, _ = rank(
            found(aweme("7000000000000000001", hours=150), aweme("7000000000000000002", hours=10)),
            Filters(),
            now=NOW,
        )
        self.assertEqual(ranked[0].aweme_id, "7000000000000000002")

    def test_filters_are_counted_by_reason(self):
        ranked, rejected = rank(
            found(
                aweme("7000000000000000001", likes=1),
                aweme("7000000000000000002", hours=24 * 30),
                aweme("7000000000000000003", hours=1),
                aweme("7000000000000000004", is_ads=True),
                aweme("7000000000000000005", desc="含肌酸广告"),
                aweme("7000000000000000006"),
            ),
            Filters(blocked_words=("肌酸",)),
            now=NOW,
            used_ids={"7000000000000000006"},
        )
        self.assertEqual(ranked, [])
        self.assertEqual(
            rejected,
            {"few_likes": 1, "too_old": 1, "too_new": 1, "ad": 1, "blocked_word": 1, "already_used": 1},
        )

    def test_merges_repeats_and_drops_reuploads(self):
        text = "想一万次不如迈出第一步 #健身"
        first = aweme("7000000000000000001", desc=text, likes=9000)
        ranked, rejected = rank(
            found(first, keyword="a")
            + found(first, keyword="b")
            + found(aweme("7000000000000000002", desc=text + " #励志")),
            Filters(),
            now=NOW,
        )
        self.assertEqual([item.aweme_id for item in ranked], ["7000000000000000001"])
        self.assertEqual(ranked[0].keywords, ["a", "b"])
        self.assertEqual(rejected, {"duplicate_caption": 1})

    def test_hashtag_only_captions_are_not_treated_as_duplicates(self):
        ranked, _ = rank(
            found(
                aweme("7000000000000000001", desc="#健身 #自律"),
                aweme("7000000000000000002", desc="#健身 #自律"),
            ),
            Filters(),
            now=NOW,
        )
        self.assertEqual(len(ranked), 2)


if __name__ == "__main__":
    unittest.main()
