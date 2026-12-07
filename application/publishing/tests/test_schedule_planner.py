import unittest
from datetime import date, datetime, time, timedelta

from application.publishing.schedule_planner import (
    PlannedPost,
    format_hours,
    parse_hours,
    plan_schedule,
    spread_hours,
)

NOW = datetime(2026, 10, 14, 20, 0).astimezone()
TOMORROW = date(2026, 10, 15)


def videos(profile_id="1", count=3, prefix="v"):
    return [{"profile_id": profile_id, "video_id": f"{prefix}{index}"} for index in range(count)]


def local(day, hour, minute=0):
    return datetime.combine(day, time(hour, minute)).astimezone()


class HoursTests(unittest.TestCase):
    def test_parse_hours_keeps_valid_unique_sorted_times(self):
        self.assertEqual(format_hours(parse_hours(["19:30", "7:05", "bad", "25:00", "19:30", ""])), ["07:05", "19:30"])

    def test_spread_hours_is_even(self):
        self.assertEqual(format_hours(spread_hours(1, "10:00", "21:00")), ["10:00"])
        self.assertEqual(format_hours(spread_hours(2, "10:00", "21:00")), ["10:00", "21:00"])
        self.assertEqual(format_hours(spread_hours(3, "10:00", "20:00")), ["10:00", "15:00", "20:00"])


class PlanScheduleTests(unittest.TestCase):
    def test_one_video_a_day_at_the_given_hour(self):
        plan = plan_schedule(videos(count=3), start_day=TOMORROW, now=NOW, hours=["17:00"])

        self.assertEqual([item["local_date"] for item in plan.assignments], ["2026-10-15", "2026-10-16", "2026-10-17"])
        self.assertTrue(all(datetime.fromisoformat(item["scheduled_at"]).astimezone().hour == 17 for item in plan.assignments))
        self.assertEqual(plan.unplaced, [])

    def test_every_n_days(self):
        plan = plan_schedule(videos(count=3), start_day=TOMORROW, now=NOW, hours=["17:00"], day_step=2)
        self.assertEqual([item["local_date"] for item in plan.assignments], ["2026-10-15", "2026-10-17", "2026-10-19"])

    def test_several_a_day_use_the_hours_in_order(self):
        plan = plan_schedule(videos(count=4), start_day=TOMORROW, now=NOW, per_day=2, hours=["12:00", "19:00", "22:00"])

        stamps = [datetime.fromisoformat(item["scheduled_at"]).astimezone() for item in plan.assignments]
        self.assertEqual([(s.date().isoformat(), s.hour) for s in stamps], [
            ("2026-10-15", 12), ("2026-10-15", 19), ("2026-10-16", 12), ("2026-10-16", 19),
        ])

    def test_without_hours_the_day_is_spread_across_the_window(self):
        plan = plan_schedule(videos(count=2), start_day=TOMORROW, now=NOW, per_day=2, window_start="10:00", window_end="20:00")
        hours = [datetime.fromisoformat(item["scheduled_at"]).astimezone().hour for item in plan.assignments]
        self.assertEqual(hours, [10, 20])

    def test_daily_cap_counts_posts_already_on_the_calendar(self):
        existing = [PlannedPost("1", local(TOMORROW, 9))]
        plan = plan_schedule(
            videos(count=3), start_day=TOMORROW, now=NOW, per_day=3, hours=["12:00", "15:00", "18:00"],
            daily_caps={"1": 2}, existing=existing,
        )

        days = [item["local_date"] for item in plan.assignments]
        self.assertEqual(days.count("2026-10-15"), 1)  # one slot left that day
        self.assertEqual(days.count("2026-10-16"), 2)

    def test_a_full_day_is_skipped_with_a_warning(self):
        existing = [PlannedPost("1", local(TOMORROW, 9)), PlannedPost("1", local(TOMORROW, 11))]
        plan = plan_schedule(videos(count=1), start_day=TOMORROW, now=NOW, hours=["17:00"], daily_caps={"1": 2}, existing=existing)

        self.assertEqual(plan.assignments[0]["local_date"], "2026-10-16")
        self.assertTrue(any("15/10" in warning for warning in plan.warnings))

    def test_minimum_gap_pushes_a_slot_later(self):
        existing = [PlannedPost("1", local(TOMORROW, 17, 0))]
        plan = plan_schedule(videos(count=1), start_day=TOMORROW, now=NOW, hours=["17:00"], min_gaps={"1": 60}, existing=existing)

        stamp = datetime.fromisoformat(plan.assignments[0]["scheduled_at"]).astimezone()
        self.assertEqual((stamp.date(), stamp.hour, stamp.minute), (TOMORROW, 18, 0))

    def test_a_slot_that_cannot_keep_the_gap_inside_the_day_moves_to_the_next_day(self):
        existing = [PlannedPost("1", local(TOMORROW, 23, 0))]
        plan = plan_schedule(videos(count=1), start_day=TOMORROW, now=NOW, hours=["23:00"], min_gaps={"1": 90}, existing=existing)
        self.assertEqual(plan.assignments[0]["local_date"], "2026-10-16")

    def test_past_and_too_close_slots_are_skipped(self):
        today = NOW.date()
        plan = plan_schedule(videos(count=1), start_day=today, now=NOW, per_day=3, hours=["19:00", "20:01", "22:00"])

        stamp = datetime.fromisoformat(plan.assignments[0]["scheduled_at"]).astimezone()
        self.assertEqual((stamp.date(), stamp.hour), (today, 22))

    def test_videos_that_do_not_fit_are_reported(self):
        plan = plan_schedule(videos(count=5), start_day=TOMORROW, now=NOW, hours=["17:00"], max_days=3)

        self.assertEqual(len(plan.assignments), 3)
        self.assertEqual([item["video_id"] for item in plan.unplaced], ["v3", "v4"])
        self.assertTrue(plan.warnings)

    def test_profiles_are_planned_independently_and_keep_input_order(self):
        mixed = [
            {"profile_id": "1", "video_id": "a"},
            {"profile_id": "2", "video_id": "b"},
            {"profile_id": "1", "video_id": "c"},
        ]
        plan = plan_schedule(mixed, start_day=TOMORROW, now=NOW, hours=["17:00"])

        self.assertEqual([item["video_id"] for item in plan.assignments], ["a", "b", "c"])
        by_video = {item["video_id"]: item["local_date"] for item in plan.assignments}
        self.assertEqual(by_video, {"a": "2026-10-15", "b": "2026-10-15", "c": "2026-10-16"})

    def test_same_input_gives_the_same_plan(self):
        args = dict(start_day=TOMORROW, now=NOW, per_day=2, hours=["12:00", "19:00"], daily_caps={"1": 3})
        self.assertEqual(
            plan_schedule(videos(count=6), **args).assignments,
            plan_schedule(videos(count=6), **args).assignments,
        )

    def test_jitter_moves_slots_within_the_range_and_the_same_day(self):
        args = dict(start_day=TOMORROW, now=NOW, per_day=2, hours=["12:00", "19:00"], jitter_minutes=20, seed="s")
        plan = plan_schedule(videos(count=20), **args)
        offsets = set()
        for item in plan.assignments:
            when = datetime.fromisoformat(item["scheduled_at"])
            self.assertEqual(when.date().isoformat(), item["local_date"])
            base = 12 if when.hour < 15 else 19
            offsets.add(round((when - local(when.date(), base)).total_seconds() / 60))
        self.assertTrue(all(-20 <= value <= 20 for value in offsets))
        self.assertGreater(len(offsets), 3)

    def test_jitter_is_repeatable_and_off_by_default(self):
        args = dict(start_day=TOMORROW, now=NOW, per_day=2, hours=["12:00", "19:00"])
        self.assertEqual(
            plan_schedule(videos(count=6), jitter_minutes=15, seed="s", **args).assignments,
            plan_schedule(videos(count=6), jitter_minutes=15, seed="s", **args).assignments,
        )
        plain = plan_schedule(videos(count=4), **args).assignments
        for item in plain:
            when = datetime.fromisoformat(item["scheduled_at"])
            self.assertIn((when.hour, when.minute), [(12, 0), (19, 0)])

    def test_jitter_still_respects_the_minimum_gap(self):
        plan = plan_schedule(
            videos(count=6), start_day=TOMORROW, now=NOW, per_day=3, hours=["10:00", "10:30", "11:00"],
            min_gaps={"1": 60}, jitter_minutes=25, seed="s",
        )
        by_day = {}
        for item in plan.assignments:
            by_day.setdefault(item["local_date"], []).append(datetime.fromisoformat(item["scheduled_at"]))
        for moments in by_day.values():
            moments.sort()
            for earlier, later in zip(moments, moments[1:]):
                self.assertGreaterEqual(later - earlier, timedelta(minutes=60))

    def test_slots_less_than_two_hours_apart_warn(self):
        close = plan_schedule(videos(count=2), start_day=TOMORROW, now=NOW, per_day=2, hours=["12:00", "13:00"])
        spaced = plan_schedule(videos(count=2), start_day=TOMORROW, now=NOW, per_day=2, hours=["12:00", "15:00"])
        self.assertTrue(any("2 giờ" in warning for warning in close.warnings))
        self.assertFalse(any("2 giờ" in warning for warning in spaced.warnings))

    def test_fewer_hours_than_per_day_warns(self):
        plan = plan_schedule(videos(count=2), start_day=TOMORROW, now=NOW, per_day=3, hours=["17:00"])
        self.assertTrue(any("khung giờ" in warning for warning in plan.warnings))
        self.assertEqual(len(plan.assignments), 2)


if __name__ == "__main__":
    unittest.main()
