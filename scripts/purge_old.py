"""Anonymise customer details older than N days (keeps order totals for accounting).

    python -m scripts.purge_old [--days 180] [--dry-run]

Orders created more than N days ago get their name, phone, address and note replaced;
customers with no newer order lose their saved name, phone and address. Item lines,
totals, payment method and status are kept. Excel files are not changed (delete or
archive old monthly files yourself if needed). Back up first: make backup.
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TextIO

from sqlalchemy import exists, select, update

from app.core.clock import utcnow
from app.db.base import init_db, make_engine, make_session_factory
from app.db.models import ConversationSession, Customer, Order

ROOT = Path(__file__).resolve().parent.parent
REMOVED = "(removed)"
REMOVED_PHONE = "0000000000"


@dataclass(frozen=True, slots=True)
class PurgeResult:
    orders: int
    customers: int


def purge(settings, days: int, *, dry_run: bool = False,
          now: datetime | None = None) -> PurgeResult:
    if days < 1:
        raise ValueError("--days must be at least 1")
    cutoff = (now or utcnow()) - timedelta(days=days)
    engine = make_engine(settings.database_url)
    try:
        init_db(engine)
        factory = make_session_factory(engine)
        with factory() as db, db.begin():
            old = (Order.created_at < cutoff) & (Order.customer_name != REMOVED)
            order_ids = list(db.scalars(select(Order.id).where(old)))
            newer = exists().where((Order.customer_id == Customer.id)
                                   & (Order.created_at >= cutoff))
            stale = (Customer.updated_at < cutoff) & ~newer & (
                (Customer.name.is_not(None)) | (Customer.phone.is_not(None))
                | (Customer.address.is_not(None)) | (Customer.display_name.is_not(None)))
            customer_ids = list(db.scalars(select(Customer.id).where(stale)))
            if not dry_run:
                if order_ids:
                    db.execute(update(Order).where(Order.id.in_(order_ids)).values(
                        customer_name=REMOVED, phone=REMOVED_PHONE, address=REMOVED,
                        note=None))
                if customer_ids:
                    db.execute(update(Customer).where(Customer.id.in_(customer_ids)).values(
                        name=None, phone=None, address=None, display_name=None))
                    # saved checkout details live in the session context too
                    pairs = db.execute(select(Customer.channel, Customer.channel_user_id)
                                       .where(Customer.id.in_(customer_ids))).all()
                    for channel, user_id in pairs:
                        db.execute(update(ConversationSession).where(
                            (ConversationSession.channel == channel)
                            & (ConversationSession.channel_user_id == user_id)
                            & (ConversationSession.updated_at < cutoff)
                        ).values(state="idle", context_json="{}", cart_json="[]",
                                 last_options_json="[]"))
    finally:
        engine.dispose()
    return PurgeResult(len(order_ids), len(customer_ids))


def main(argv: Sequence[str] | None = None, *, settings=None, out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.purge_old",
                                     description=__doc__.split("\n")[0])
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--dry-run", action="store_true", help="only count, change nothing")
    args = parser.parse_args(argv)
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    try:
        res = purge(settings, args.days, dry_run=args.dry_run)
    except ValueError as exc:
        out.write(f"ERROR: {exc}\n")
        return 2
    verb = "Would anonymise" if args.dry_run else "Anonymised"
    out.write(f"{verb} {res.orders} order(s) and {res.customers} customer(s) older than "
              f"{args.days} days\n")
    return 0


if __name__ == "__main__":
    import os

    os.chdir(ROOT)
    raise SystemExit(main())
