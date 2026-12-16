"""Tests must never write into the real error history (runtime/logs/diagnostics)."""
import tempfile
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_diagnostics(monkeypatch):
    from services.integrations import diagnostic_artifact_service as service

    with tempfile.TemporaryDirectory() as directory:
        monkeypatch.setattr(service, "logs_dir", lambda *a, **k: Path(directory))
        yield
