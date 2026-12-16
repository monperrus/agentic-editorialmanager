"""Shared fixtures: hand-written pages shaped like Editorial Manager's (no live data)."""

from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def page():
    return lambda name: (FIXTURES / name).read_text()
