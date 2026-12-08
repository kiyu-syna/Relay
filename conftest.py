"""Tests must never write into the real error history (runtime/logs/diagnostics)."""
import tempfile
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _no_account(monkeypatch):
    """Tests do not sign in or ask the licence server; the account tests pass their own."""
    monkeypatch.setenv("RELAY_LICENSE_SERVER", "")


@pytest.fixture(autouse=True)
def _isolated_diagnostics(monkeypatch):
    from services.integrations import diagnostic_artifact_service as service

    with tempfile.TemporaryDirectory() as directory:
        monkeypatch.setattr(service, "logs_dir", lambda *a, **k: Path(directory))
        yield
