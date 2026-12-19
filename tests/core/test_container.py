"""Container wiring, menu reload and the periodic job runner."""
from __future__ import annotations

from app.core.menu import Menu
from app.main import run_periodic_once
from tests.conftest import MENU_FILE


def test_reload_menu_reaches_every_service(container) -> None:
    calls = []
    container.nlu.reload_menu = lambda m: calls.append(m)
    menu = Menu.load(MENU_FILE)
    container.reload_menu(menu)
    assert container.menu is menu
    assert container.engine.menu is menu
    assert container.orders.menu is menu
    assert calls == [menu]


def test_order_service_offers_payment_service_methods(container) -> None:
    assert container.orders.methods_provider() == container.payments.available_methods()


async def test_periodic_jobs_are_isolated(container) -> None:
    called = []

    async def broken() -> None:
        called.append("reconcile")
        raise RuntimeError("provider down")

    async def excel() -> int:
        called.append("excel")
        return 0

    container.payments.reconcile = broken
    container.orders.retry_pending_excel = excel
    await run_periodic_once(container, purge=True)
    assert called == ["reconcile", "excel"]
