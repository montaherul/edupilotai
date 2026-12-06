"""Test configuration: make the project importable no matter where pytest runs."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("EDUPILOT_TESTING", "1")


@pytest.fixture(autouse=True)
def _force_sqlite(monkeypatch):
    """Keep tests on local SQLite when no explicit Postgres test DB is configured."""
    if os.getenv("EDUPILOT_TEST_POSTGRES") == "1":
        return
    monkeypatch.setenv("DATABASE_URL", "")
    try:
        from edupilot import config

        monkeypatch.setattr(config, "DATABASE_URL", "")
    except Exception:
        pass

