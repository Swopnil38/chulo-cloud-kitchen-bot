"""Shared fixtures: isolated settings and a container factory."""
from __future__ import annotations

import asyncio
import contextlib
import inspect
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from app.config import Settings
from app.container import Container, build_container
from app.core.stubs import LoggingNotifier, NullSink, StaticNLU

REPO_ROOT = Path(__file__).resolve().parent.parent
MENU_FILE = REPO_ROOT / "data" / "menu.yaml"
FAQ_FILE = REPO_ROOT / "data" / "faq.md"
MESSAGES_FILE = REPO_ROOT / "data" / "messages.yaml"

_BUILD_KWARGS = {
    name for name, p in inspect.signature(build_container).parameters.items()
    if p.kind is inspect.Parameter.KEYWORD_ONLY
}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # Fonepay is only offered once its QR image exists (FonepayProvider.configured)
    (tmp_path / "fonepay_qr.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    return Settings(
        _env_file=None,
        app_env="dev",
        database_url=f"sqlite:///{tmp_path}/t.db",
        excel_dir=str(tmp_path / "orders"),
        tickets_dir=str(tmp_path / "tickets"),
        log_dir=str(tmp_path / "logs"),
        fonepay_qr_image=str(tmp_path / "fonepay_qr.png"),
        menu_file=str(MENU_FILE),
        # offers change totals; they have their own tests (tests/core/test_offers.py)
        offers_file="",
        faq_file=str(FAQ_FILE),
        messages_file=str(MESSAGES_FILE),
        printer_backend="file",
        llm_provider="none",
        kitchen_password="test",
        app_secret_key="test",
        kitchen_phone="9800000000",
        open_hours="00:00-23:59",
        # the tap-to-order link message is covered by its own tests (tests/web/test_order_page.py
        # and tests/core/test_web_order.py); elsewhere chats keep one reply per message
        web_order_enabled=False,
        # liquor rules have their own tests (tests/core/test_liquor.py, tests/web/test_store_*);
        # elsewhere the chat menu stays food only and never depends on the clock
        liquor_enabled=False,
        liquor_hours="00:00-00:00",
        whatsapp_notify_web_orders=False,
    )


@pytest.fixture
def make_container(settings: Settings) -> Iterator[Callable[..., Container]]:
    """make_container(**overrides): build_container kwargs pass through, the rest are Settings."""
    built: list[Container] = []

    def _make(**overrides: object) -> Container:
        kwargs = {k: overrides.pop(k) for k in list(overrides) if k in _BUILD_KWARGS}
        s = settings.model_copy(update=overrides) if overrides else settings
        kwargs.setdefault("notifier", LoggingNotifier())
        kwargs.setdefault("sink", NullSink())
        kwargs.setdefault("nlu", StaticNLU())
        c = build_container(s, **kwargs)
        built.append(c)
        return c

    yield _make
    for c in built:
        with contextlib.suppress(Exception):
            asyncio.run(c.http.aclose())
        c.engine_db.dispose()
