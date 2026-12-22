"""Seed script."""
from __future__ import annotations

import io

from sqlalchemy import func, select

from app.contracts import OrderStatus, PaymentMethod
from app.db.base import make_engine, make_session_factory
from app.db.models import Customer, Order, Payment
from scripts import seed


def _counts(settings):
    engine = make_engine(settings.database_url)
    with make_session_factory(engine)() as db:
        out = (db.scalar(select(func.count(Customer.id))),
               db.scalar(select(func.count(Order.id))),
               db.scalar(select(func.count(Payment.id))))
    engine.dispose()
    return out


def test_seed_creates_customers_orders_and_payments(settings) -> None:
    out = io.StringIO()
    assert seed.main(["--orders", "14"], settings=settings, out=out) == 0
    customers, orders, payments = _counts(settings)
    assert (customers, orders) == (5, 14)
    assert payments > 0
    text = out.getvalue()
    assert "Seeded 5 customers and 14 orders" in text


def test_seed_covers_all_statuses_and_methods(settings) -> None:
    views = seed.seed(settings, 14, out=io.StringIO())
    assert {v.status for v in views} == set(OrderStatus)
    assert {v.payment_method for v in views} == set(PaymentMethod)
    assert all(v.phone.startswith("98000000") for v in views)
    assert all(v.total == v.subtotal + v.delivery_fee for v in views)
    assert all(v.subtotal >= settings.min_order_npr for v in views)
    refs = [v.order_ref for v in views]
    assert len(set(refs)) == len(refs)


def test_seed_is_deterministic(settings, tmp_path) -> None:
    a = seed.seed(settings, 6, out=io.StringIO())
    other = settings.model_copy(update={"database_url": f"sqlite:///{tmp_path}/other.db"})
    b = seed.seed(other, 6, out=io.StringIO())
    assert [(v.total, [ln.item_code for ln in v.lines]) for v in a] == \
           [(v.total, [ln.item_code for ln in v.lines]) for v in b]


def test_seed_reset(settings) -> None:
    seed.main(["--orders", "3"], settings=settings, out=io.StringIO())
    seed.main(["--orders", "2", "--reset"], settings=settings, out=io.StringIO())
    assert _counts(settings)[1] == 2


def test_seed_reset_refused_in_prod_without_yes(settings) -> None:
    prod = settings.model_copy(update={"app_env": "prod"})
    out = io.StringIO()
    assert seed.main(["--reset"], settings=prod, out=out) == 2
    assert "Refusing" in out.getvalue()


def test_seed_with_excel_uses_sink(settings) -> None:
    out = io.StringIO()
    assert seed.main(["--orders", "7", "--with-excel"], settings=settings, out=out) == 0
    assert "Excel: wrote" in out.getvalue()


def test_check_menu(settings, tmp_path) -> None:
    out = io.StringIO()
    assert seed.main(["--check-menu"], settings=settings, out=out) == 0
    assert "MOMO-CHK-STEAM" in out.getvalue() and "OK" in out.getvalue()
    bad = tmp_path / "bad.yaml"
    bad.write_text("categories: []\n")
    out = io.StringIO()
    broken = settings.model_copy(update={"menu_file": str(bad)})
    assert seed.main(["--check-menu"], settings=broken, out=out) == 1
    assert "MENU INVALID" in out.getvalue()


def test_seed_flags_demo_orders_with_liquor_for_an_id_check(settings) -> None:
    from app.core.menu import Menu
    liquor = {i.code for i in Menu.load(settings.menu_file).all_items() if i.is_liquor}
    views = seed.seed(settings, 14, out=io.StringIO())
    with_liquor = [v for v in views if any(ln.item_code in liquor for ln in v.lines)]
    assert with_liquor, "demo data should include a liquor order"
    assert all(v.age_check == any(ln.item_code in liquor for ln in v.lines) for v in views)
