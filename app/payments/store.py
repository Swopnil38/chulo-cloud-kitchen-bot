"""Queries on the `payments` table (owned by the payments workstream)."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.contracts import OrderView
from app.db.models import Order, Payment

_SECRET_KEYS = {"signature", "secret", "key", "authorization"}


def scrub(raw: dict[str, Any]) -> dict[str, Any]:
    """Drop anything that looks like a secret before storing a provider response."""
    return {k: v for k, v in raw.items() if str(k).lower() not in _SECRET_KEYS}


def dump(raw: dict[str, Any]) -> str:
    return json.dumps(scrub(raw), default=str)[:4000]


def load_raw(payment: Payment) -> dict[str, Any]:
    try:
        data = json.loads(payment.raw_json or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def get_by_ref(session_factory: sessionmaker, provider: str, provider_ref: str) -> Payment | None:
    with session_factory() as db:
        return db.scalar(select(Payment).where(Payment.provider == provider,
                                               Payment.provider_ref == provider_ref))


def get(session_factory: sessionmaker, payment_id: int) -> Payment | None:
    with session_factory() as db:
        return db.get(Payment, payment_id)


def for_order(session_factory: sessionmaker, order_id: int) -> list[Payment]:
    with session_factory() as db:
        return list(db.scalars(select(Payment).where(Payment.order_id == order_id)
                               .order_by(Payment.id)).all())


def latest_open(session_factory: sessionmaker, order_id: int, provider: str) -> Payment | None:
    with session_factory() as db:
        return db.scalar(select(Payment).where(
            Payment.order_id == order_id, Payment.provider == provider,
            Payment.status.in_(("initiated", "pending")),
        ).order_by(Payment.id.desc()).limit(1))


def open_since(session_factory: sessionmaker, since: datetime) -> list[Payment]:
    """Open attempts (initiated/pending) created at or after `since`."""
    with session_factory() as db:
        return list(db.scalars(select(Payment).where(
            Payment.status.in_(("initiated", "pending")), Payment.created_at >= since,
        ).order_by(Payment.id)).all())


def open_before(session_factory: sessionmaker, before: datetime) -> list[Payment]:
    with session_factory() as db:
        return list(db.scalars(select(Payment).where(
            Payment.status.in_(("initiated", "pending")), Payment.created_at < before,
        ).order_by(Payment.id)).all())


def create(session_factory: sessionmaker, *, order: OrderView, provider: str,
           provider_ref: str, status: str, now: datetime,
           raw: dict[str, Any] | None = None) -> Payment:
    with session_factory() as db, db.begin():
        payment = Payment(order_id=order.id, provider=provider, provider_ref=provider_ref,
                          amount=order.total, status=status, raw_json=dump(raw or {}),
                          created_at=now)
        db.add(payment)
        db.flush()
        return payment


def get_or_create(session_factory: sessionmaker, *, order: OrderView, provider: str,
                  provider_ref: str, status: str, now: datetime) -> tuple[Payment, bool]:
    """Get the (provider, provider_ref) row or create it. Returns (row, created)."""
    existing = get_by_ref(session_factory, provider, provider_ref)
    if existing is not None:
        return existing, False
    try:
        return create(session_factory, order=order, provider=provider,
                      provider_ref=provider_ref, status=status, now=now), True
    except IntegrityError:  # created concurrently
        row = get_by_ref(session_factory, provider, provider_ref)
        assert row is not None
        return row, False


def next_attempt_number(session_factory: sessionmaker, order_id: int, provider: str) -> int:
    with session_factory() as db:
        n = db.scalar(select(func.count(Payment.id)).where(Payment.order_id == order_id,
                                                          Payment.provider == provider))
    return int(n or 0) + 1


def update(session_factory: sessionmaker, payment_id: int, *, status: str | None = None,
           provider_txn_id: str | None = None, raw: dict[str, Any] | None = None,
           verified_at: datetime | None = None) -> tuple[str, str]:
    """Update one row. Returns (old_status, new_status)."""
    with session_factory() as db, db.begin():
        payment = db.get(Payment, payment_id)
        if payment is None:
            raise LookupError(f"payment {payment_id} not found")
        old = payment.status
        if status is not None:
            payment.status = status
        if provider_txn_id:
            payment.provider_txn_id = provider_txn_id[:64]
        if raw is not None:
            payment.raw_json = dump(raw)
        if verified_at is not None:
            payment.verified_at = verified_at
        return old, payment.status


def set_order_alert(session_factory: sessionmaker, order_id: int, alert: str,
                    now: datetime) -> None:
    """Flag an order for staff (shown in red on the kitchen board)."""
    with session_factory() as db, db.begin():
        order = db.get(Order, order_id)
        if order is not None:
            order.payment_alert = alert[:80]
            order.updated_at = now
