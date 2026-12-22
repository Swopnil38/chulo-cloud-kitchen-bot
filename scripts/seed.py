"""Seed the database with demo customers and today's orders, or validate the menu.

Usage:
    python -m scripts.seed [--reset [--yes]] [--orders 12] [--with-excel]
                           [--check-menu] [--check-messages]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import TextIO

from sqlalchemy.engine import make_url

from app.config import Settings, get_settings
from app.contracts import Channel, OrderStatus, OrderView, PaymentMethod, PaymentStatus
from app.core.clock import local_day_bounds_utc, to_local, utcnow
from app.core.menu import Menu, MenuError
from app.db import repo
from app.db.base import init_db, make_engine, make_session_factory
from app.db.models import Order, OrderItem, Payment

DEMO_CUSTOMERS = [
    (Channel.WHATSAPP, "9779800000001", "Sita Sharma", "9800000001",
     "Baneshwor, near Everest Bank, Kathmandu"),
    (Channel.MESSENGER, "demo-psid-0002", "Ram Thapa", "9800000002",
     "Jhamsikhel, opposite St. Mary's School, Lalitpur"),
    (Channel.INSTAGRAM, "demo-igsid-0003", "Gita Gurung", "9800000003",
     "Lazimpat, behind the French Embassy, Kathmandu"),
    (Channel.WHATSAPP, "9779800000004", "Hari Shrestha", "9800000004",
     "Kupondole Height, near Hotel Himalaya, Lalitpur"),
    (Channel.MESSENGER, "demo-psid-0005", "Maya Tamang", "9800000005",
     "Chabahil, near Ganesh Mandir, Kathmandu"),
]
STATUS_CYCLE = [
    OrderStatus.CONFIRMED, OrderStatus.PREPARING, OrderStatus.READY,
    OrderStatus.OUT_FOR_DELIVERY, OrderStatus.DELIVERED, OrderStatus.AWAITING_PAYMENT,
    OrderStatus.CANCELLED,
]
METHOD_CYCLE = [PaymentMethod.COD, PaymentMethod.ESEWA, PaymentMethod.KHALTI,
                PaymentMethod.FONEPAY]
NOTES = [None, None, "less spicy", None, "extra achar please", None, "ring the bell twice"]


def _sqlite_path(database_url: str) -> Path | None:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        return None
    return Path(url.database)


def reset_database(settings: Settings, out: TextIO) -> None:
    path = _sqlite_path(settings.database_url)
    if path is None:
        out.write("--reset only supports SQLite files; nothing deleted\n")
        return
    for suffix in ("", "-wal", "-shm", "-journal"):
        p = Path(str(path) + suffix)
        if p.exists():
            p.unlink()
    out.write(f"deleted {path}\n")


def check_menu(settings: Settings, out: TextIO) -> int:
    try:
        menu = Menu.load(settings.menu_file)
    except MenuError as exc:
        out.write(f"MENU INVALID: {exc}\n")
        return 1
    out.write(f"Menu {settings.menu_file} OK (version {menu.version}, {menu.currency})\n")
    out.write(f"{'Code':<16} {'Name':<24} {'Price':>7}  {'Category':<18} Flags\n")
    for cat in menu.categories:
        for item in cat.items:
            flags = ",".join(f for f, on in (("veg", item.veg),
                                              ("HIDDEN", not item.available)) if on)
            out.write(f"{item.code:<16} {item.name:<24} {item.price:>7}  {cat.title:<18} "
                      f"{flags}\n")
    return 0


def check_messages(settings: Settings, out: TextIO) -> int:
    from app.core.messages import Messages, MessagesError

    try:
        wording = Messages.load(settings.messages_file)
    except MessagesError as exc:
        out.write("MESSAGES INVALID:\n  " + str(exc).replace("; ", "\n  ") + "\n")
        return 1
    out.write(f"Messages {settings.messages_file} OK ({len(wording.texts)} texts)\n")
    return 0


def _payment_for(method: PaymentMethod,
                 status: OrderStatus) -> tuple[PaymentStatus, bool, str | None]:
    """(payment_status, payment_claimed, paid_ref) consistent with the order status."""
    if status is OrderStatus.AWAITING_PAYMENT:
        if method is PaymentMethod.FONEPAY:
            return PaymentStatus.PENDING, True, None
        return PaymentStatus.PENDING, False, None
    if status is OrderStatus.CANCELLED:
        return (PaymentStatus.FAILED if method is not PaymentMethod.COD
                else PaymentStatus.UNPAID), False, None
    if method is PaymentMethod.COD:
        if status is OrderStatus.DELIVERED:
            return PaymentStatus.PAID, False, "cash"
        return PaymentStatus.COD_DUE, False, None
    return PaymentStatus.PAID, False, None


def seed(settings: Settings, n_orders: int = 12, *, with_excel: bool = False,
         out: TextIO = sys.stdout) -> list[OrderView]:
    rng = random.Random(42)
    menu = Menu.load(settings.menu_file)
    items = [i for i in menu.all_items() if i.available]
    engine = make_engine(settings.database_url)
    init_db(engine)
    factory = make_session_factory(engine)
    now = utcnow()
    local_now = to_local(now, settings.timezone)
    day_start, _ = local_day_bounds_utc(local_now.date(), settings.timezone)
    minutes_today = max(int((now - day_start).total_seconds() // 60) - 1, 1)

    views: list[OrderView] = []
    with factory() as db, db.begin():
        customers = []
        for channel, uid, name, phone, address in DEMO_CUSTOMERS:
            cust = repo.get_or_create_customer(db, channel, uid, display_name=name)
            cust.name, cust.phone, cust.address = name, phone, address
            customers.append(cust)
        db.flush()
        for idx in range(n_orders):
            cust = customers[idx % len(customers)]
            status = STATUS_CYCLE[idx % len(STATUS_CYCLE)]
            method = METHOD_CYCLE[idx % len(METHOD_CYCLE)]
            if status is OrderStatus.AWAITING_PAYMENT and method is PaymentMethod.COD:
                method = PaymentMethod.ESEWA
            created = now - timedelta(minutes=rng.randint(0, min(minutes_today, 600)))
            picks = rng.sample(items, k=rng.randint(1, 3))
            lines = [(item, rng.randint(1, 3)) for item in picks]
            subtotal = sum(item.price * qty for item, qty in lines)
            while subtotal < settings.min_order_npr and lines[0][1] < 20:
                lines[0] = (lines[0][0], lines[0][1] + 1)
                subtotal = sum(item.price * qty for item, qty in lines)
            fee = (0 if settings.free_delivery_above_npr
                   and subtotal >= settings.free_delivery_above_npr else settings.delivery_fee_npr)
            pay_status, claimed, paid_ref = _payment_for(method, status)
            ref = repo.next_order_ref(db, settings.order_prefix,
                                      to_local(created, settings.timezone).date())
            confirmed = status not in (OrderStatus.AWAITING_PAYMENT,) and not (
                status is OrderStatus.CANCELLED and idx % 2 == 0)
            order = Order(
                order_ref=ref, customer_id=cust.id, channel=cust.channel,
                channel_user_id=cust.channel_user_id, customer_name=cust.name,
                phone=cust.phone, address=cust.address, note=NOTES[idx % len(NOTES)],
                subtotal=subtotal, delivery_fee=fee, total=subtotal + fee,
                payment_method=method.value, payment_status=pay_status.value,
                status=status.value, excel_written=False, print_count=1 if confirmed else 0,
                payment_claimed=claimed, created_at=created,
                age_check=any(item.is_liquor for item, _ in lines),
                confirmed_at=created + timedelta(minutes=1) if confirmed else None,
                last_printed_at=created + timedelta(minutes=1) if confirmed else None,
                updated_at=created + timedelta(minutes=rng.randint(1, 30)),
            )
            order.items = [OrderItem(item_code=i.code, name=i.name, unit_price=i.price, qty=q,
                                     line_total=i.price * q) for i, q in lines]
            db.add(order)
            db.flush()
            if method is not PaymentMethod.COD:
                provider_ref = {
                    PaymentMethod.ESEWA: f"{ref}-1",
                    PaymentMethod.KHALTI: f"demo-pidx-{order.id:04d}",
                    PaymentMethod.FONEPAY: ref,
                }[method]
                pstatus = {PaymentStatus.PAID: "completed", PaymentStatus.FAILED: "failed",
                           PaymentStatus.PENDING: "pending"}.get(pay_status, "initiated")
                db.add(Payment(order_id=order.id, provider=method.value,
                               provider_ref=provider_ref, amount=order.total, status=pstatus,
                               provider_txn_id=f"DEMO{order.id:06d}" if pstatus == "completed"
                               else None,
                               raw_json=json.dumps({"seed": True}), created_at=created,
                               verified_at=created if pstatus == "completed" else None))
                if pay_status is PaymentStatus.PAID:
                    order.paid_ref = "staff" if method is PaymentMethod.FONEPAY else provider_ref
            views.append(order.to_view())

    if with_excel:
        views = asyncio.run(_write_excel(settings, factory, views, out))
    engine.dispose()

    out.write(f"Seeded {len(DEMO_CUSTOMERS)} customers and {len(views)} orders "
              f"into {settings.database_url}\n")
    out.write(f"{'Ref':<16} {'Status':<17} {'Method':<8} {'Payment':<8} {'Total':>7}  Customer\n")
    for v in views:
        out.write(f"{v.order_ref:<16} {v.status.value:<17} {v.payment_method.value:<8} "
                  f"{v.payment_status.value:<8} {v.total:>7}  {v.customer_name}\n")
    return views


async def _write_excel(settings: Settings, factory, views: list[OrderView],
                       out: TextIO) -> list[OrderView]:
    from app.kitchen.sink import build_order_sink

    sink = build_order_sink(settings)
    updated: list[OrderView] = []
    written = 0
    for view in views:
        if view.confirmed_at is not None and await sink.retry_excel(view):
            with factory() as db, db.begin():
                order = db.get(Order, view.id)
                order.excel_written = True
                view = order.to_view()
            written += 1
        updated.append(view)
    out.write(f"Excel: wrote {written} confirmed orders\n")
    return updated


def main(argv: Sequence[str] | None = None, *, settings: Settings | None = None,
         out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.seed", description=__doc__.split(
        "\n")[0])
    parser.add_argument("--reset", action="store_true", help="delete the SQLite database first")
    parser.add_argument("--yes", action="store_true", help="confirm --reset when APP_ENV=prod")
    parser.add_argument("--orders", type=int, default=12, help="number of demo orders (12)")
    parser.add_argument("--with-excel", action="store_true",
                        help="write confirmed demo orders to the monthly Excel file")
    parser.add_argument("--check-menu", action="store_true",
                        help="only validate menu.yaml and print it")
    parser.add_argument("--check-messages", action="store_true",
                        help="only validate messages.yaml (the bot's wording)")
    args = parser.parse_args(argv)
    settings = settings or get_settings()

    if args.check_menu:
        return check_menu(settings, out)
    if args.check_messages:
        return check_messages(settings, out)
    if args.reset:
        if settings.app_env == "prod" and not args.yes:
            out.write("Refusing to --reset in prod without --yes\n")
            return 2
        reset_database(settings, out)
    try:
        seed(settings, max(args.orders, 0), with_excel=args.with_excel, out=out)
    except MenuError as exc:
        out.write(f"MENU INVALID: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
