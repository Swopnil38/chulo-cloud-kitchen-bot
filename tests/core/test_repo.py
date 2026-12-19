"""Shared repo queries."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from app.contracts import Channel
from app.db import repo
from app.db.models import ProcessedMessage


def test_claim_message_id_once(container) -> None:
    with container.session_factory() as db, db.begin():
        assert repo.claim_message_id(db, "m1", Channel.WHATSAPP)
    with container.session_factory() as db, db.begin():
        assert repo.is_processed(db, "m1")
        assert not repo.claim_message_id(db, "m1", Channel.WHATSAPP)
        assert not repo.is_processed(db, "m2")


def test_purge_processed(container) -> None:
    old = datetime.now(UTC) - timedelta(days=8)
    with container.session_factory() as db, db.begin():
        db.add(ProcessedMessage(message_id="old", channel="whatsapp", received_at=old))
        repo.claim_message_id(db, "new", Channel.WHATSAPP)
    with container.session_factory() as db, db.begin():
        assert repo.purge_processed(db) == 1
        assert repo.is_processed(db, "new")


def test_window_and_inbound(container) -> None:
    now = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)
    with container.session_factory() as db, db.begin():
        assert repo.last_inbound_at(db, Channel.WHATSAPP, "u") is None
        assert not repo.within_window(db, Channel.WHATSAPP, "u", now)
        repo.touch_inbound(db, Channel.WHATSAPP, "u", now)
    with container.session_factory() as db:
        assert repo.last_inbound_at(db, Channel.WHATSAPP, "u") == now
        assert repo.within_window(db, Channel.WHATSAPP, "u", now + timedelta(hours=23))
        assert not repo.within_window(db, Channel.WHATSAPP, "u", now + timedelta(hours=24))


def test_customer_get_or_create_updates_display_name(container) -> None:
    with container.session_factory() as db, db.begin():
        a = repo.get_or_create_customer(db, Channel.WHATSAPP, "u", display_name="Sita")
        b = repo.get_or_create_customer(db, Channel.WHATSAPP, "u", display_name="Sita S")
        assert a.id == b.id and b.display_name == "Sita S"


def test_next_order_ref(container) -> None:
    from app.contracts import PaymentMethod
    from app.core.cart import Cart

    with container.session_factory() as db:
        assert repo.next_order_ref(db, "CK", date(2026, 12, 19)) == "CK-261219-001"
    cart = Cart()
    cart.add("MOMO-CHK-STEAM", 2)
    for _ in range(2):
        container.orders.create_order(channel=Channel.CLI, user_id="u", cart=cart,
                                      name="Sita", phone="9800000001",
                                      address="Baneshwor, Kathmandu", note=None,
                                      method=PaymentMethod.COD)
    with container.session_factory() as db:
        assert repo.next_order_ref(db, "CK", date(2026, 12, 19)) == "CK-261219-003"
        assert repo.next_order_ref(db, "CK", date(2026, 12, 20)) == "CK-261220-001"
