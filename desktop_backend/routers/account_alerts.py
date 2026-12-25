"""Account problems a person has to fix (signed out, QR check, CAPTCHA, lock), from every part of Relay."""
from __future__ import annotations

from fastapi import HTTPException

from core import account_alerts


def register_routes(app, context, protected) -> None:
    account_alerts.ALERTS.set_profile_names(context.comments._profile_name)

    @app.get("/api/account-alerts", dependencies=protected)
    def account_alerts_list() -> dict:
        return {"alerts": account_alerts.ALERTS.list(), "holds": account_alerts.ALERTS.holds()}

    @app.get("/api/account-alerts/history/{profile_id}", dependencies=protected)
    def account_history(profile_id: str, platform: str = "") -> dict:
        return {"events": account_alerts.ALERTS.history(profile_id, platform)}

    @app.post("/api/account-alerts/recheck/{profile_id}/{platform}", dependencies=protected)
    def account_recheck(profile_id: str, platform: str) -> dict:
        if platform not in account_alerts.PLATFORM_NAMES:
            raise HTTPException(status_code=400, detail="Nền tảng không hợp lệ.")
        if (context.local_profiles.get(profile_id) or {}).get("active"):
            raise HTTPException(status_code=409, detail="Hãy đóng cửa sổ đăng nhập rồi kiểm tra lại.")
        try:
            result = context.manual_publish.ready_check.recheck_account(profile_id, platform)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {**result, "hold": account_alerts.verification_hold(profile_id, platform)}

    @app.post("/api/account-alerts/{alert_id}/dismiss", dependencies=protected)
    def account_alerts_dismiss(alert_id: str) -> dict:
        if not account_alerts.ALERTS.dismiss(alert_id):
            raise HTTPException(status_code=404, detail="Không còn cảnh báo này.")
        return {"ok": True}
