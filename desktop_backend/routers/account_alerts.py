"""Account problems a person has to fix (signed out, QR check, CAPTCHA, lock), from every part of Relay."""
from __future__ import annotations

from fastapi import HTTPException

from core import account_alerts


def register_routes(app, context, protected) -> None:
    account_alerts.ALERTS.set_profile_names(context.comments._profile_name)

    @app.get("/api/account-alerts", dependencies=protected)
    def account_alerts_list() -> dict:
        return {"alerts": account_alerts.ALERTS.list()}

    @app.post("/api/account-alerts/{alert_id}/dismiss", dependencies=protected)
    def account_alerts_dismiss(alert_id: str) -> dict:
        if not account_alerts.ALERTS.dismiss(alert_id):
            raise HTTPException(status_code=404, detail="Không còn cảnh báo này.")
        return {"ok": True}
