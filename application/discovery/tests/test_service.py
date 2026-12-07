import tempfile
import time
import unittest
from contextlib import contextmanager
from unittest import mock

from application.discovery.collector import PageResult, search_url
from application.discovery.ranking import Candidate
from application.discovery.service import (
    READ_AT_MOST, TRANSLATE_BATCH, DiscoveryService, clean_settings,
)


HOUR = 3600
START = 1_800_000_000


def candidate(number=1, *, likes=1000, shares=10, hours_old=5, urls=("https://cdn/v.mp4",), is_ad=False):
    aweme_id = f"7000000000000000{number:03d}"
    return Candidate(
        aweme_id=aweme_id, desc=f"video số {number} {aweme_id}", author="kênh", followers=500, likes=likes,
        comments=0, shares=shares, collects=0, create_time=START - hours_old * HOUR, duration_s=20,
        width=1080, height=1920, is_ad=is_ad, download_url=urls[0] if urls else "",
        sec_uid="chan", download_urls=list(urls),
    )


def answer(*candidates):
    return PageResult(list(candidates), answered=True)


class FakePage:
    def __init__(self):
        self.signed_in = True
        # One result per keyword, or per kind of search; anything not listed gets `default`.
        self.by_keyword = {}
        self.by_search = {}
        self.default = answer(candidate(1))
        self.searched = []
        self.page_size = 10
        self.clicked = []
        self.verified = True
        self.shown_to_user = []
        self.scrolled_through = []

    def logged_in(self):
        return self.signed_in

    def pause(self, low, high):
        pass

    def wait_for_verification(self, keyword, *, tab, sort_type, publish_time, timeout_seconds):
        self.shown_to_user.append((keyword, tab, sort_type, publish_time))
        return self.verified

    def search(self, keyword, *, tab, sort_type, publish_time, enough, progress, clicks=()):
        self.clicked = list(clicks)
        self.searched.append((keyword, tab, sort_type, publish_time))
        result = self.by_search.get((tab, sort_type, publish_time), self.by_keyword.get(keyword, self.default))
        # Results arrive a page at a time and scrolling stops once there are enough.
        shown = []
        for start in range(0, len(result.candidates), self.page_size):
            shown = result.candidates[: start + self.page_size]
            progress(shown)
            if enough(shown):
                break
        self.scrolled_through.append(len(shown))
        return PageResult(list(shown), blocked=result.blocked, answered=result.answered, exhausted=result.exhausted,
                          unapplied=result.unapplied)


class FakeCollector:
    def __init__(self, page):
        self.page = page
        # Whether each browser opened was a visible one.
        self.windows = []

    @contextmanager
    def session(self, profile_id, cancel, *, headed=False):
        self.windows.append(headed)
        yield self.page


class FakeSelections:
    def __init__(self, pending=None):
        self.pending = pending
        self.items = []

    def active(self):
        return self.pending

    def create(self, source_url):
        self.source_url = source_url
        return {"id": "s1"}

    def complete(self, session_id, items):
        self.items = items
        return {"id": session_id, "selected_count": len(items)}

    def cancel(self, session_id):
        pass


class ServiceTestCase(unittest.TestCase):
    def setUp(self):
        # The real logger writes into the app's own log file, where fake refusals would look real.
        silenced = mock.patch("application.discovery.service.logger")
        silenced.start()
        self.addCleanup(silenced.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.clock = [START]
        self.page = FakePage()
        self.selections = FakeSelections()
        self.service = self.make_service()
        self.service.update_settings({"profile_id": "3", "keywords": ["无畏契约"]})

    def make_service(self):
        return DiscoveryService(
            self.selections, directory=self.folder, collector=FakeCollector(self.page),
            used_ids=set, now=lambda: self.clock[0],
        )

    def run_action(self, action):
        self.service.run(action)
        self.service.wait(10)
        return self.service.snapshot()["status"]

    def shown(self, name="videos"):
        return [row["aweme_id"][-3:] for row in self.service.snapshot()[name]]


class SettingsTests(ServiceTestCase):
    def test_values_are_clamped_and_old_settings_ignored(self):
        settings = clean_settings({}, {"search_hours": 0, "keywords": [" a ", "a", "", "b"], "recheck_limit": 25})
        self.assertEqual(settings["search_hours"], 1)
        self.assertEqual(settings["keywords"], ["a", "b"])
        self.assertNotIn("recheck_limit", settings)

    def test_auto_mode_needs_a_profile(self):
        self.service.update_settings({"profile_id": ""})
        with self.assertRaises(ValueError):
            self.service.update_settings({"auto_enabled": True})

    def test_settings_and_results_survive_a_restart(self):
        self.run_action("search")
        restarted = self.make_service()
        self.assertEqual(restarted.settings["keywords"], ["无畏契约"])
        self.assertEqual(len(restarted.snapshot()["videos"]), 1)


class OldDataTests(ServiceTestCase):
    def test_rows_saved_by_an_older_version_are_not_shown(self):
        self.service._save("videos.json", [{"aweme_id": "1", "likes": 5}])
        self.assertEqual(self.make_service().snapshot()["videos"], [])


class ScanTests(ServiceTestCase):
    def many(self, first, last, **options):
        return answer(*(candidate(number, **options) for number in range(first, last + 1)))

    def test_opens_only_the_search_box_page_by_default(self):
        self.run_action("search")
        self.assertEqual(self.page.searched, [("无畏契约", "general", 0, 0)])

    def test_chosen_filters_go_into_the_one_page_opened(self):
        self.service.update_settings({"tab": "video", "sort_type": 2, "publish_time": 7})
        self.run_action("search")
        self.assertEqual(self.page.searched, [("无畏契约", "video", 2, 7)])
        with self.assertRaises(ValueError):
            self.service.update_settings({"publish_time": 3})

    def test_every_search_uses_the_search_box_address(self):
        base = "https://www.douyin.com/root/search/%E7%93%A6"
        self.assertEqual(search_url("瓦", tab="general"), base + "?type=general")
        self.assertEqual(
            search_url("瓦", tab="general", publish_time=7), base + "?type=general&sort_type=0&publish_time=7")
        self.assertEqual(
            search_url("瓦", tab="video", sort_type=2), base + "?type=video&sort_type=2&publish_time=0")

    def test_a_filter_without_an_address_form_is_clicked_with_the_others(self):
        self.service.update_settings({"sort_type": 2, "publish_time": 7, "duration": 1})
        self.run_action("search")
        self.assertEqual(self.page.searched, [("无畏契约", "general", 0, 0)])
        self.assertEqual(self.page.clicked, [("排序依据", "最新发布"), ("发布时间", "一周内"), ("视频时长", "1分钟以下")])

    def test_a_filter_that_cannot_be_clicked_shows_the_page_to_the_user(self):
        self.service.update_settings({"scope": 3})
        self.page.default = PageResult(unapplied="搜索范围 还未看过")
        status = self.run_action("search")
        self.assertIn("Không bấm được bộ lọc", status["error"])
        self.assertEqual(self.service.collector.windows, [False, True])

    def test_keeps_douyins_order_however_old_or_popular(self):
        self.page.default = answer(
            candidate(3, likes=5, hours_old=2000), candidate(1, likes=900_000), candidate(2, hours_old=1))
        self.run_action("search")
        self.assertEqual(self.shown(), ["003", "001", "002"])

    def test_lists_everything_read_and_stops_a_page_that_never_runs_out(self):
        self.page.default = self.many(1, 500)
        self.run_action("search")
        self.assertEqual(self.page.scrolled_through, [READ_AT_MOST])
        self.assertEqual(len(self.shown()), READ_AT_MOST)

    def test_the_next_scan_lists_only_videos_not_listed_before(self):
        self.service.update_settings({"skip_seen": True})
        self.run_action("search")
        self.clock[0] += 60
        self.page.default = answer(candidate(1), candidate(2))
        status = self.run_action("search")
        self.assertEqual(self.shown(), ["002"])
        self.assertIn("đã bỏ 1 video", status["message"])

    def test_without_skipping_the_same_videos_return_unmarked(self):
        self.service.update_settings({"skip_seen": False})
        self.run_action("search")
        self.clock[0] += 60
        self.run_action("search")
        rows = self.service.snapshot()["videos"]
        self.assertEqual([(row["aweme_id"][-3:], row["is_new"]) for row in rows], [("001", False)])

    def test_nothing_new_gives_an_empty_list_and_says_why(self):
        self.service.update_settings({"skip_seen": True})
        self.run_action("search")
        self.clock[0] += 60
        status = self.run_action("search")
        self.assertEqual(self.shown(), [])
        self.assertIn("0 video", status["message"])
        self.assertIn("đã bỏ 1 video", status["message"])

    def test_keywords_take_turns_without_repeats_or_ads(self):
        self.service.update_settings({"keywords": ["a", "b"]})
        self.page.by_keyword = {
            "a": answer(candidate(1), candidate(2, is_ad=True), candidate(3)),
            "b": answer(candidate(1), candidate(4), candidate(5)),
        }
        self.run_action("search")
        self.assertEqual(self.shown(), ["001", "004", "003", "005"])


class SafetyTests(ServiceTestCase):
    def test_refusal_turns_automatic_mode_off_and_keeps_the_list(self):
        self.run_action("search")
        self.service.update_settings({"auto_enabled": True})
        self.page.default = PageResult(blocked="verify_check", answered=True)
        status = self.run_action("search")
        self.assertIn("verify_check", status["error"])
        self.assertFalse(self.service.settings["auto_enabled"])
        self.assertEqual(self.shown(), ["001"])

    def test_a_captcha_opens_that_search_in_a_window_for_the_user(self):
        self.page.default = PageResult(blocked="verify_check", answered=True)
        status = self.run_action("search")
        self.assertEqual(self.service.collector.windows, [False, True])
        self.assertEqual(self.page.shown_to_user, [("无畏契约", "general", 0, 0)])
        self.assertIn("trả kết quả trở lại", status["error"])
        # Solving it does not start searching again by itself.
        self.assertEqual(len(self.page.searched), 1)
        self.assertFalse(status["busy"])

    def test_says_so_when_the_window_closes_without_results(self):
        self.page.verified = False
        self.page.default = PageResult(blocked="verify_check", answered=True)
        status = self.run_action("search")
        self.assertIn("chưa trả kết quả", status["error"])

    def test_other_refusals_open_no_window(self):
        self.page.default = PageResult(blocked="status_code=8 limited", answered=True)
        self.run_action("search")
        self.assertEqual(self.service.collector.windows, [False])

    def test_silent_search_pages_stop_the_scan(self):
        self.service.update_settings({"keywords": ["a", "b", "c"]})
        self.page.default = PageResult()
        status = self.run_action("search")
        self.assertIn("không trả dữ liệu", status["error"])
        self.assertEqual(len(self.page.searched), 2)

    def test_logged_out_profile_is_not_searched(self):
        self.page.signed_in = False
        status = self.run_action("search")
        self.assertIn("đăng nhập", status["error"])
        self.assertEqual(self.page.searched, [])

    def test_there_is_no_hourly_limit(self):
        self.service.update_settings({"skip_seen": False})
        for _ in range(30):
            self.assertEqual(self.run_action("search")["error"], "")
            self.clock[0] += 60
        self.assertEqual(len(self.page.searched), 30)

    def test_automatic_search_runs_once_per_interval(self):
        self.assertFalse(self.service.run_if_due())
        self.service.update_settings({"auto_enabled": True})
        self.assertTrue(self.service.run_if_due())
        self.service.wait(10)
        self.clock[0] += HOUR
        self.assertFalse(self.service.run_if_due())
        self.clock[0] += HOUR + 60
        self.assertTrue(self.service.run_if_due())
        self.service.wait(10)
        self.assertEqual(len(self.page.searched), 2)

    def test_one_task_at_a_time(self):
        self.service._status["busy"] = True
        with self.assertRaises(RuntimeError):
            self.service.run("search")


class PlayUrlTests(ServiceTestCase):
    def test_gives_the_links_of_a_listed_video(self):
        self.run_action("search")
        self.assertEqual(self.service.play_urls(candidate(1).aweme_id), ["https://cdn/v.mp4"])
        self.assertNotIn("download_urls", self.service.snapshot()["videos"][0])

    def test_unknown_video_is_refused(self):
        with self.assertRaises(ValueError):
            self.service.play_urls("123456")


class TranslationTests(ServiceTestCase):
    def setUp(self):
        super().setUp()
        self.asked = []
        self.refusing = False

    def translator(self, texts):
        self.asked.append(list(texts))
        return {} if self.refusing else {text: f"vi: {text}" for text in texts}

    def start(self):
        self.service = DiscoveryService(
            self.selections, directory=self.folder, collector=FakeCollector(self.page),
            used_ids=set, now=lambda: self.clock[0], translator=self.translator,
        )
        self.service.update_settings({"profile_id": "3", "keywords": ["无畏契约"]})

    def settle(self):
        for _ in range(500):
            with self.service._lock:
                if not self.service._translating:
                    return
            time.sleep(0.01)
        self.fail("translation did not finish")

    def descriptions(self):
        return {row["aweme_id"][-3:]: row["desc_vi"] for row in self.service.snapshot()["videos"]}

    def test_a_scan_translates_what_it_listed(self):
        self.start()
        self.page.default = answer(candidate(1), candidate(2))
        self.run_action("search")
        self.settle()
        self.assertEqual(self.descriptions(), {
            "001": "vi: " + candidate(1).desc, "002": "vi: " + candidate(2).desc,
        })

    def test_without_a_translator_the_list_has_no_translation(self):
        self.run_action("search")
        self.assertEqual(self.descriptions(), {"001": ""})

    def test_a_translated_description_is_not_asked_for_again(self):
        self.start()
        self.run_action("search")
        self.settle()
        self.service.translate_soon()
        self.settle()
        self.assertEqual(sum(len(batch) for batch in self.asked), 1)

    def test_translations_survive_a_restart(self):
        self.start()
        self.run_action("search")
        self.settle()
        self.start()
        self.assertEqual(self.descriptions(), {"001": "vi: " + candidate(1).desc})
        self.service.translate_soon()
        self.settle()
        self.assertEqual(len(self.asked), 1)

    def test_a_refusing_service_leaves_the_list_working_and_is_asked_again_later(self):
        self.start()
        self.refusing = True
        self.run_action("search")
        self.settle()
        self.assertEqual(self.shown(), ["001"])
        self.assertEqual(self.descriptions(), {"001": ""})
        self.refusing = False
        self.service.translate_soon()
        self.settle()
        self.assertEqual(self.descriptions(), {"001": "vi: " + candidate(1).desc})

    def test_a_translator_that_fails_does_not_break_the_scan(self):
        self.start()
        self.service.translator = mock.Mock(side_effect=RuntimeError("boom"))
        status = self.run_action("search")
        self.settle()
        self.assertEqual(status["error"], "")
        self.assertEqual(self.shown(), ["001"])

    def test_descriptions_of_videos_no_longer_listed_are_forgotten(self):
        self.start()
        self.run_action("search")
        self.settle()
        self.page.default = answer(candidate(2))
        self.run_action("search")
        self.settle()
        self.assertEqual(list(self.service.translations), [candidate(2).desc])

    def test_a_long_list_is_sent_in_batches_and_each_batch_is_shown_when_done(self):
        self.start()
        self.page.default = answer(*[candidate(number) for number in range(1, 41)])
        self.run_action("search")
        self.settle()
        self.assertTrue(all(len(batch) <= TRANSLATE_BATCH for batch in self.asked))
        self.assertEqual(sum(len(batch) for batch in self.asked), 40)
        self.assertEqual(len(self.service.translations), 40)


class SendToPublishTests(ServiceTestCase):
    def test_creates_a_draft_with_download_links(self):
        self.run_action("search")
        self.service.send_to_publish([candidate(1).aweme_id])
        item = self.selections.items[0]
        self.assertEqual(item["download_urls"], ["https://cdn/v.mp4"])
        self.assertEqual(item["duration_ms"], 20_000)
        self.assertEqual(self.selections.source_url, "https://www.douyin.com/user/chan")

    def test_publishes_a_video_as_it_is_even_beside_a_waiting_draft(self):
        self.run_action("search")
        self.selections.pending = {"id": "old"}
        sent = {}
        self.selections.submit = lambda session_id, **wanted: sent.update(wanted, id=session_id)
        video_id = candidate(1).aweme_id
        self.service.publish([{"video_id": video_id, "caption": "mô tả", "scheduled_at": ""}], ("p",), "lô")
        self.assertEqual(self.selections.items[0]["download_urls"], ["https://cdn/v.mp4"])
        self.assertEqual((sent["id"], sent["targets"], sent["items"][0]["caption"]), ("s1", ("p",), "mô tả"))

    def test_does_not_hide_an_unfinished_draft(self):
        self.run_action("search")
        self.selections.pending = {"id": "old"}
        with self.assertRaises(RuntimeError):
            self.service.send_to_publish([candidate(1).aweme_id])
        self.assertEqual(self.selections.items, [])

    def test_unknown_video_or_missing_link_is_refused(self):
        with self.assertRaises(ValueError):
            self.service.send_to_publish(["123456"])
        self.page.default = answer(candidate(1, urls=()))
        self.run_action("search")
        with self.assertRaises(ValueError):
            self.service.send_to_publish([candidate(1).aweme_id])


if __name__ == "__main__":
    unittest.main()
