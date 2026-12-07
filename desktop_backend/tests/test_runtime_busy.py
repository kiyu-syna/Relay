import unittest
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from desktop_backend.routers import runtime


class RuntimeBusyTests(unittest.TestCase):
    def busy(self, jobs, tests):
        context = SimpleNamespace(
            jobs=SimpleNamespace(list_jobs=lambda **_: jobs),
            test_uploads=SimpleNamespace(snapshot=lambda: tests),
        )
        app = FastAPI()
        runtime.register_routes(app, context, [], _profile_summary=None)
        return TestClient(app).get("/api/runtime/busy").json()["busy"]

    def test_idle_relay_can_be_updated(self):
        self.assertEqual(self.busy([{"active": False}], {"1": {"active": False}}), 0)

    def test_running_jobs_and_test_uploads_are_counted(self):
        self.assertEqual(self.busy([{"active": True}, {}], {"1": {"active": True}}), 2)


if __name__ == "__main__":
    unittest.main()
