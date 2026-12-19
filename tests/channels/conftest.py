"""Fixtures for tests/channels (owned by the meta-channels workstream)."""
from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.channels.base import ChannelAdapter
from app.config import Settings

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "webhooks"
APP_SECRET = "test-app-secret"


@pytest.fixture(autouse=True)
def _no_retry_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ChannelAdapter, "retry_delay", 0.0)


@pytest.fixture
def load_fixture() -> Callable[[str], dict[str, Any]]:
    def _load(name: str) -> dict[str, Any]:
        return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return _load


META_OVERRIDES: dict[str, Any] = {
    "public_base_url": "https://bot.example.com",
    "meta_app_secret": APP_SECRET,
    "meta_verify_token": "verify-me",
    "messenger_enabled": True,
    "messenger_page_access_token": "PAGE-TOKEN",
    "instagram_enabled": True,
    "instagram_access_token": "IG-TOKEN",
    "whatsapp_enabled": True,
    "whatsapp_access_token": "WA-TOKEN",
    "whatsapp_phone_number_id": "100000000000003",
}


@pytest.fixture
def meta_settings(settings: Settings) -> Settings:
    return settings.model_copy(update=META_OVERRIDES)


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=5) as client:
        yield client
