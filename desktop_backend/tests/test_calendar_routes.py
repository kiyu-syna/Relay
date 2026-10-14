import unittest
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from desktop_backend.routers import calendar as calendar_routes


class CalendarRoutesTests(unittest.TestCase):
    def setUp(self):
        self.calendar = Mock()
        app = FastAPI()
        calendar_routes.register_routes(app, None, [], calendar=self.calendar)
        self.client = TestClient(app)

    def test_overview_passes_the_range_through(self):
        self.calendar.overview.return_value = {"items": [], "unscheduled": [], "profiles": {}}

        response = self.client.get("/api/calendar", params={"start": "2026-10-01T00:00:00Z", "end": "2026-11-01T00:00:00Z"})

        self.assertEqual(response.status_code, 200)
        self.calendar.overview.assert_called_once_with("2026-10-01T00:00:00Z", "2026-11-01T00:00:00Z")

    def test_move_maps_errors_to_http_codes(self):
        body = {"moves": [{"profile_id": "1", "video_id": "9", "scheduled_at": None}]}
        self.calendar.move.return_value = {"applied": True, "warnings": [], "moved": []}
        self.assertEqual(self.client.post("/api/calendar/move", json=body).status_code, 200)
        self.calendar.move.assert_called_with(
            [{"profile_id": "1", "video_id": "9", "scheduled_at": None}], allow_over_limit=False
        )

        for error, status in ((KeyError("x"), 404), (FileNotFoundError("gone"), 404), (RuntimeError("busy"), 409), (ValueError("bad"), 409)):
            self.calendar.move.side_effect = error
            self.assertEqual(self.client.post("/api/calendar/move", json=body).status_code, status)

    def test_move_validates_the_payload(self):
        self.assertEqual(self.client.post("/api/calendar/move", json={"moves": []}).status_code, 422)

    def test_plan_converts_the_start_day(self):
        self.calendar.plan.return_value = {"assignments": [], "unplaced": [], "warnings": []}

        response = self.client.post(
            "/api/calendar/plan",
            json={"videos": [{"profile_id": "1", "video_id": "9"}], "start_day": "2026-10-20", "per_day": 2, "hours": ["10:00", "18:00"]},
        )

        self.assertEqual(response.status_code, 200)
        kwargs = self.calendar.plan.call_args.kwargs
        self.assertEqual(kwargs["start_day"].isoformat(), "2026-10-20")
        self.assertEqual(kwargs["per_day"], 2)
        self.assertEqual(kwargs["hours"], ["10:00", "18:00"])

    def test_plan_rejects_a_bad_date(self):
        response = self.client.post(
            "/api/calendar/plan",
            json={"videos": [{"profile_id": "1", "video_id": "9"}], "start_day": "tomorrow"},
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
