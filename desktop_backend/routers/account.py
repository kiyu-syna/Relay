from html import escape

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from services.account.license_service import LicenseError, license_service


def _page(title: str, text: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        '<!doctype html><meta charset="utf-8"><title>Relay</title>'
        '<body style="font:15px system-ui;background:#0c0f14;color:#e6edf3;display:grid;place-content:center;height:100vh;margin:0;text-align:center">'
        f"<h2>{escape(title)}</h2><p>{escape(text)}</p>",
        status_code=status_code,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


class OrderRequest(BaseModel):
    plan_code: str = Field(min_length=1, max_length=32)


def register_routes(app, protected, *, service=license_service) -> None:
    @app.get("/api/account", dependencies=protected)
    def account(refresh: bool = False) -> dict:
        return service.status(refresh=refresh)

    @app.post("/api/account/sign-in", dependencies=protected)
    def sign_in(request: Request) -> dict:
        try:
            return {"url": service.sign_in_url(request.url.port)}
        except LicenseError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/account/order", dependencies=protected)
    def order(body: OrderRequest) -> dict:
        try:
            return {"url": service.checkout_url(body.plan_code)}
        except LicenseError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/account/sign-out", dependencies=protected)
    def sign_out() -> dict:
        service.sign_out()
        return service.status()

    # Opened by the browser after signing in, so it has no access token. The one-time state is what proves it.
    @app.get("/api/account/callback")
    def callback(token: str = "", state: str = "") -> HTMLResponse:
        try:
            service.complete_sign_in(token, state)
        except LicenseError as exc:
            return _page("Chưa đăng nhập được", str(exc), 400)
        return _page("Đã đăng nhập", "Bạn có thể đóng tab này và quay lại Relay.")
