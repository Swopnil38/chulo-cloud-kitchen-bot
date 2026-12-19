"""WhatsApp message budget."""
from __future__ import annotations

from datetime import UTC, datetime

from app.contracts import Channel


def test_record_counts_only_billable_whatsapp(container) -> None:
    b = container.budget
    b.record(Channel.WHATSAPP, "u1", "text", ok=True)
    b.record(Channel.WHATSAPP, "u1", "image", ok=True, api_calls=2)
    b.record(Channel.WHATSAPP, "u1", "text", ok=False, error="131047")
    b.record(Channel.MESSENGER, "u2", "text", ok=True)
    assert b.used_this_month(Channel.WHATSAPP) == 3
    assert b.used_this_month(Channel.MESSENGER) == 0
    status = {s.channel: s for s in b.status()}
    assert status[Channel.WHATSAPP].used == 3
    assert status[Channel.WHATSAPP].free_quota == 1000
    assert status[Channel.MESSENGER].used == 1
    assert status[Channel.MESSENGER].free_quota is None


def test_lean_mode_and_warning(core) -> None:
    c = core(whatsapp_monthly_free=3, whatsapp_budget_warn_at=2)
    b = c.budget
    assert not b.lean_mode(Channel.WHATSAPP)
    b.record(Channel.WHATSAPP, "u", "text", ok=True, api_calls=2)
    wa = next(s for s in b.status() if s.channel is Channel.WHATSAPP)
    assert wa.warn and not wa.lean
    b.record(Channel.WHATSAPP, "u", "text", ok=True)
    assert b.lean_mode(Channel.WHATSAPP)
    assert not b.lean_mode(Channel.MESSENGER)


def test_new_month_resets(container, clock) -> None:
    b = container.budget
    b.record(Channel.WHATSAPP, "u", "text", ok=True)
    assert b.used_this_month(Channel.WHATSAPP) == 1
    clock.now = datetime(2027, 1, 1, 0, 1, tzinfo=UTC)
    assert b.used_this_month(Channel.WHATSAPP) == 0
