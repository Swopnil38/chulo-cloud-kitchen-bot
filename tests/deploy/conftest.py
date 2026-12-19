"""Fixtures for tests/deploy (owned by its workstream)."""
from __future__ import annotations

import io

import pytest


@pytest.fixture
def out() -> io.StringIO:
    return io.StringIO()
