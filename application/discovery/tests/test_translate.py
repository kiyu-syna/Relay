import unittest
from unittest import mock

import requests

from application.discovery import translate


def reply(status=200, body=None):
    response = mock.Mock()
    response.status_code = status
    if isinstance(body, Exception):
        response.json.side_effect = body
    else:
        response.json.return_value = body
    return response


def google(*pieces):
    """The shape the endpoint answers with: [[[translated, original, ...], ...], ...]."""
    return [[[piece, "原文", None, None] for piece in pieces], None, "zh-CN"]


class WorthTranslatingTests(unittest.TestCase):
    def test_symbols_numbers_and_emoji_alone_are_left(self):
        for text in ("", "   ", "# @ 123 ...", "🔥🔥"):
            self.assertFalse(translate.worth_translating(text), text)

    def test_words_are_translated(self):
        for text in ("今天的比赛 #游戏", "hello #tag", "健身", "#健身 #自律"):
            self.assertTrue(translate.worth_translating(text), text)


class TranslateOneTests(unittest.TestCase):
    def test_joins_the_pieces_the_service_splits_a_text_into(self):
        with mock.patch.object(translate.requests, "post", return_value=reply(body=google("Xin chào ", "các bạn"))) as post:
            self.assertEqual(translate.translate_one("你好大家"), "Xin chào các bạn")
        self.assertEqual(post.call_args.kwargs["data"], {"q": "你好大家"})
        self.assertEqual(post.call_args.kwargs["params"]["tl"], "vi")

    def test_cuts_a_very_long_text(self):
        with mock.patch.object(translate.requests, "post", return_value=reply(body=google("ok"))) as post:
            translate.translate_one("长" * 5000)
        self.assertEqual(len(post.call_args.kwargs["data"]["q"]), translate.MAX_CHARS)

    def test_an_error_status_is_a_refusal(self):
        with mock.patch.object(translate.requests, "post", return_value=reply(429)):
            with self.assertRaises(translate.TranslationRefused):
                translate.translate_one("你好")

    def test_the_spare_address_answers_when_the_first_is_rate_limited(self):
        answers = [reply(429), reply(body=[["Xin chào", "zh-CN"]])]
        with mock.patch.object(translate.requests, "post", side_effect=answers) as post:
            self.assertEqual(translate.translate_one("你好"), "Xin chào")
        self.assertEqual(post.call_args.args[0], translate.SPARE_ENDPOINT)

    def test_no_connection_is_a_refusal(self):
        with mock.patch.object(translate.requests, "post", side_effect=requests.ConnectionError()):
            with self.assertRaises(translate.TranslationRefused):
                translate.translate_one("你好")

    def test_a_strange_answer_is_a_refusal(self):
        for body in ("nope", [], ValueError("not json")):
            with mock.patch.object(translate.requests, "post", return_value=reply(body=body)):
                with self.assertRaises(translate.TranslationRefused):
                    translate.translate_one("你好")


class TranslateManyTests(unittest.TestCase):
    def test_translates_each_text_once_and_skips_what_has_nothing_to_say(self):
        calls = []

        def fake(text, language="vi", session=None):
            calls.append(text)
            return f"vi:{text}"

        with mock.patch.object(translate, "translate_one", side_effect=fake):
            result = translate.translate_many(["你好", "你好", "# 123", "再见"])
        self.assertEqual(result, {"你好": "vi:你好", "再见": "vi:再见"})
        self.assertEqual(sorted(calls), ["你好", "再见"])

    def test_a_refusal_keeps_what_was_done_and_stops_asking(self):
        # Sequential: one worker makes the order, and so what was done before the refusal, certain.
        def fake(text, language="vi", session=None):
            if text == "二":
                raise translate.TranslationRefused("429")
            return f"vi:{text}"

        with mock.patch.object(translate, "WORKERS", 1), mock.patch.object(translate, "translate_one", side_effect=fake):
            result = translate.translate_many(["一", "二", "三"])
        self.assertEqual(result.get("一"), "vi:一")
        self.assertNotIn("二", result)

    def test_nothing_to_translate_makes_no_request(self):
        with mock.patch.object(translate, "translate_one") as one:
            self.assertEqual(translate.translate_many(["#12", ""]), {})
        one.assert_not_called()
