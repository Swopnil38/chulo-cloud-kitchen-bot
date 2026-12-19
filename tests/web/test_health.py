"""Health endpoint test (core)."""
from __future__ import annotations


def test_healthz(client) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}
