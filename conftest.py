"""Tests must never write into the real error history (runtime/logs/diagnostics) or account alerts."""
import tempfile
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_diagnostics(monkeypatch):
    from services.integrations import diagnostic_artifact_service as service

    with tempfile.TemporaryDirectory() as directory:
        monkeypatch.setattr(service, "logs_dir", lambda *a, **k: Path(directory))
        yield


@pytest.fixture(autouse=True)
def _isolated_account_alerts(monkeypatch):
    """Nor into the real account alerts, nor show Windows notices."""
    from core import account_alerts

    with tempfile.TemporaryDirectory() as directory:
        alerts = account_alerts.AccountAlerts(Path(directory) / "alerts.json", notify=lambda *_args: True)
        monkeypatch.setattr(account_alerts, "ALERTS", alerts)
        yield alerts
