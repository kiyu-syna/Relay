from urllib.parse import parse_qs, urlparse

import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from desktop_backend.routers import account
from services.account.license_service import LicenseError, LicenseService


class Server:
    def __init__(self):
        self.status_code = 200
        self.license = {"status": "trial", "offline_until": "2027-01-04T00:00:00Z", "expires_at": "2027-01-08T00:00:00Z"}
        self.down = False
        self.asked = []

    def __call__(self, url, json, timeout):
        self.asked.append((url, json))
        if self.down:
            raise requests.ConnectionError()
        answer = requests.Response()
        answer.status_code = self.status_code
        if url.endswith("/api/relay/order"):
            answer.json = lambda: {"order": {"checkout_url": f"https://pay.example.test/{json['plan_code']}"}}
            return answer
        answer.json = lambda: {"ok": True, "user": {"email": "a@example.test"}, "license": self.license}
        return answer


class Clock:
    now = 1798761600.0  # 2027-01-01

    def __call__(self):
        return self.now


@pytest.fixture
def setup(tmp_path):
    server, clock = Server(), Clock()
    service = LicenseService("https://licence.example.test", tmp_path / "account.dat", server, clock)
    app = FastAPI()
    account.register_routes(app, [], service=service)
    return service, server, clock, TestClient(app, base_url="http://127.0.0.1:51000")


def sign_in(client):
    url = client.post("/api/account/sign-in").json()["url"]
    query = parse_qs(urlparse(url).query)
    assert query["port"] == ["51000"]
    return client.get("/api/account/callback", params={"token": "dynasub_sess_test", "state": query["client_state"][0]})


def test_without_a_server_nothing_is_locked(tmp_path):
    service = LicenseService("", tmp_path / "account.dat")
    assert service.status() == {"required": False, "can_publish": True, "signed_in": False}
    service.ensure_can_publish()


def test_sign_in_unlocks_and_sign_out_locks(setup):
    service, server, _, client = setup
    with pytest.raises(LicenseError, match="đăng nhập"):
        service.ensure_can_publish()
    assert sign_in(client).status_code == 200
    assert client.get("/api/account").json()["email"] == "a@example.test"
    service.ensure_can_publish()
    assert b"dynasub_sess_test" not in service.path.read_bytes() or __import__("os").name != "nt"
    assert client.post("/api/account/sign-out").json()["status"] == "signed_out"
    assert server.asked[-1][0].endswith("/api/relay/sign-out")


def test_buying_opens_the_payment_page_of_the_chosen_plan(setup):
    _, _, _, client = setup
    assert client.post("/api/account/order", json={"plan_code": "combo_1m"}).status_code == 409
    sign_in(client)
    assert client.post("/api/account/order", json={"plan_code": "combo_1m"}).json()["url"] == "https://pay.example.test/combo_1m"


def test_a_callback_relay_did_not_start_is_refused(setup):
    service, _, _, client = setup
    client.post("/api/account/sign-in")
    answer = client.get("/api/account/callback", params={"token": "dynasub_sess_test", "state": "guess"})
    assert answer.status_code == 400
    assert not service.status()["signed_in"]


def test_offline_works_for_the_days_the_server_gave(setup):
    service, server, clock, client = setup
    sign_in(client)
    server.down = True
    clock.now += 2 * 86400
    assert service.status()["can_publish"]
    clock.now += 2 * 86400
    status = service.status()
    assert (status["can_publish"], status["status"], status["signed_in"]) == (False, "offline", True)


def test_a_clock_set_back_does_not_help(setup):
    service, server, clock, client = setup
    sign_in(client)
    server.down = True
    clock.now -= 5 * 86400
    assert not service.status()["can_publish"]


def test_an_ended_plan_and_a_revoked_sign_in(setup):
    service, server, clock, client = setup
    sign_in(client)
    server.license = {"status": "expired", "offline_until": None}
    assert service.status(refresh=True)["status"] == "expired"
    with pytest.raises(LicenseError, match="hết hạn"):
        service.ensure_can_publish()
    server.status_code = 403
    assert service.status(refresh=True)["status"] == "signed_out"
