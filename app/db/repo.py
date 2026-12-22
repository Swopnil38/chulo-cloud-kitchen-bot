"""Small shared synchronous queries; the caller owns the Session and transaction."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.contracts import Channel
from app.db.models import ConversationSession, Customer, Order, ProcessedMessage


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def is_processed(db: Session, message_id: str) -> bool:
    return db.get(ProcessedMessage, message_id) is not None


def claim_message_id(db: Session, message_id: str, channel: Channel) -> bool:
    """INSERT the id in the caller's transaction. False on duplicate (caller rolls back)."""
    try:
        with db.begin_nested():
            db.add(ProcessedMessage(message_id=message_id, channel=str(channel),
                                    received_at=datetime.now(UTC)))
            db.flush()
    except IntegrityError:
        return False
    return True


def purge_processed(db: Session, older_than_days: int = 7) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=older_than_days)
    result = db.execute(delete(ProcessedMessage).where(ProcessedMessage.received_at < cutoff))
    return int(result.rowcount or 0)


def get_or_create_customer(db: Session, channel: Channel, user_id: str,
                           display_name: str | None = None) -> Customer:
    cust = db.scalar(select(Customer).where(Customer.channel == str(channel),
                                            Customer.channel_user_id == user_id))
    if cust is None:
        cust = Customer(channel=str(channel), channel_user_id=user_id, display_name=display_name)
        db.add(cust)
        db.flush()
    elif display_name and cust.display_name != display_name:
        cust.display_name = display_name
    return cust


def get_or_create_session(db: Session, channel: Channel, user_id: str) -> ConversationSession:
    sess = db.scalar(select(ConversationSession).where(
        ConversationSession.channel == str(channel),
        ConversationSession.channel_user_id == user_id))
    if sess is None:
        sess = ConversationSession(channel=str(channel), channel_user_id=user_id, state="idle",
                                   cart_json="[]", context_json="{}", last_options_json="[]",
                                   updated_at=datetime.now(UTC))
        db.add(sess)
        db.flush()
    return sess


def touch_inbound(db: Session, channel: Channel, user_id: str, at: datetime) -> None:
    sess = get_or_create_session(db, channel, user_id)
    sess.last_inbound_at = at


def last_inbound_at(db: Session, channel: Channel, user_id: str) -> datetime | None:
    value = db.scalar(select(ConversationSession.last_inbound_at).where(
        ConversationSession.channel == str(channel),
        ConversationSession.channel_user_id == user_id))
    return _aware(value)


def within_window(db: Session, channel: Channel, user_id: str, now: datetime,
                  hours: int = 24) -> bool:
    last = last_inbound_at(db, channel, user_id)
    if last is None:
        return False
    return _aware(now) - last < timedelta(hours=hours)


def next_order_ref(db: Session, prefix: str, local_date: date) -> str:
    """`{prefix}-{YYMMDD}-{NNN}`; call inside the transaction that inserts the order."""
    stem = f"{prefix}-{local_date:%y%m%d}-"
    refs = db.scalars(select(Order.order_ref).where(Order.order_ref.like(f"{stem}%"))).all()
    highest = 0
    for ref in refs:
        tail = ref[len(stem):]
        if tail.isdigit():
            highest = max(highest, int(tail))
    return f"{stem}{highest + 1:03d}"


# ---------------------------------------------------------------- staff handoff

@dataclass(frozen=True, slots=True)
class Handoff:
    """A customer who asked for staff; the bot is quiet in that chat until `until`."""
    session_id: int
    channel: Channel
    user_id: str
    name: str
    phone: str | None
    since: datetime | None
    until: datetime


def _handoff_times(context_json: str | None) -> tuple[datetime | None, datetime | None]:
    try:
        ctx = json.loads(context_json or "{}")
        until = datetime.fromisoformat(ctx["handoff_until"])
    except (ValueError, TypeError, KeyError):
        return None, None
    try:
        since = datetime.fromisoformat(ctx.get("handoff_since") or "")
    except (ValueError, TypeError):
        since = None
    return _aware(since), _aware(until)


def active_handoffs(db: Session, now: datetime) -> list[Handoff]:
    """Chats where the customer asked for staff and the pause has not run out, oldest first."""
    rows = db.scalars(select(ConversationSession).where(
        ConversationSession.context_json.like('%"handoff_until"%'))).all()
    out: list[Handoff] = []
    for sess in rows:
        since, until = _handoff_times(sess.context_json)
        if until is None or until <= _aware(now):
            continue
        cust = db.scalar(select(Customer).where(Customer.channel == sess.channel,
                                                Customer.channel_user_id == sess.channel_user_id))
        name = (cust.name or cust.display_name) if cust else None
        phone = cust.phone if cust and cust.phone else None
        out.append(Handoff(session_id=sess.id, channel=Channel(sess.channel),
                           user_id=sess.channel_user_id, name=name or "Customer",
                           phone=phone, since=since, until=until))
    out.sort(key=lambda h: h.since or h.until)
    return out


def end_handoff(db: Session, session_id: int) -> bool:
    """Turn the bot back on for one chat. False when there was no pause to end."""
    sess = db.get(ConversationSession, session_id)
    if sess is None:
        return False
    try:
        ctx = json.loads(sess.context_json or "{}")
    except ValueError:
        return False
    if not isinstance(ctx, dict) or "handoff_until" not in ctx:
        return False
    ctx.pop("handoff_until", None)
    ctx.pop("handoff_since", None)
    sess.context_json = json.dumps(ctx)
    return True
