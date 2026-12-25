"""Tests must never write into the real error history (runtime/logs/diagnostics) or account alerts."""
import pytest


@pytest.fixture(autouse=True)
def _isolated_diagnostics(monkeypatch, tmp_path):
    from services.integrations import diagnostic_artifact_service as service

    monkeypatch.setattr(service, "logs_dir", lambda *a, **k: tmp_path / "logs")


@pytest.fixture(autouse=True)
def _isolated_account_alerts(monkeypatch, tmp_path):
    """Nor into the real account alerts, nor show Windows notices."""
    from core import account_alerts

    alerts = account_alerts.AccountAlerts(tmp_path / "alerts.json", notify=lambda *_args: True)
    monkeypatch.setattr(account_alerts, "ALERTS", alerts)
    return alerts
