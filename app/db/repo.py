"""Small shared synchronous queries; the caller owns the Session and transaction."""
from __future__ import annotations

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
