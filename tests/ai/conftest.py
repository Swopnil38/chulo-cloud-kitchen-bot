"""Fixtures for tests/ai (owned by the meta-channels workstream)."""
from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest

from app.ai.keyword import KeywordNLU
from app.core.menu import Menu
from tests.conftest import FAQ_FILE, MENU_FILE


@pytest.fixture
def menu() -> Menu:
    return Menu.load(MENU_FILE)


@pytest.fixture
def faq_text() -> str:
    return FAQ_FILE.read_text(encoding="utf-8")


@pytest.fixture
def keyword(menu: Menu, faq_text: str) -> KeywordNLU:
    return KeywordNLU(menu, faq_text)


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=5) as client:
        yield client
