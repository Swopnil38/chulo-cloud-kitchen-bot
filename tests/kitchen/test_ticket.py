"""Ticket rendering: width limits, content and a golden text snapshot."""
from __future__ import annotations

import pytest

from app.contracts import PaymentMethod, PaymentStatus
from app.kitchen.ticket import payment_label, render_ticket, ticket_to_text
from tests.kitchen.conftest import sample_order

GOLDEN_48 = """\
            Himalayan Cloud Kitchen
------------------------------------------------
                 CK-261219-007
                2026-12-19 11:45
                  via WhatsApp
------------------------------------------------
2 x Chicken Steam Momo                       440
1 x Coke 500ml                                80
------------------------------------------------
NOTE: less spicy
------------------------------------------------
Subtotal                                     520
Delivery                                     100
TOTAL (Rs)                                   620
------------------------------------------------
eSewa - PAID
------------------------------------------------
Sita Sharma
9800000001
Baneshwor, near Everest Bank, Kathmandu
------------------------------------------------

"""


def _render(order, columns=48, **kw):
    return render_ticket(order, kitchen_name="Himalayan Cloud Kitchen", columns=columns,
                         tz="Asia/Kathmandu", **kw)


def test_golden_text(order) -> None:
    assert ticket_to_text(_render(order)) == GOLDEN_48


@pytest.mark.parametrize("columns", [32, 42, 48])
def test_every_line_fits(columns: int) -> None:
    order = sample_order(
        customer_name="Ramchandra Prasad Bhattarai Upadhyaya Sharma",
        address="Ward 10, New Baneshwor, behind the big Everest Bank building, opposite the "
                "Bhatbhateni supermarket, Kathmandu 44600 " + "x" * 80,
        note="Please make it less spicy and add extra tomato achar, no onion " * 3,
        lines=sample_order().lines * 2,
        total=123456, subtotal=123356,
    )
    ticket = _render(order, columns=columns)
    for line in ticket.lines:
        assert len(line.text) <= columns
        if line.double:
            assert len(line.text) <= columns // 2
    for row in ticket_to_text(ticket).splitlines():
        assert len(row) <= columns


def test_long_item_name_wraps_and_keeps_price(order) -> None:
    from app.contracts import OrderLine

    long = sample_order(lines=(OrderLine("X", "Extra Large Family Chicken Thakali Set Deluxe", 999,
                                         1, 999),))
    text = ticket_to_text(_render(long, columns=32))
    first = text.splitlines()[6]
    assert first.startswith("1 x Extra") and first.endswith("999")


def test_reprint_marker_and_devanagari_kept(order) -> None:
    t = _render(sample_order(customer_name="सीता शर्मा"), reprint=True)
    text = ticket_to_text(t)
    assert "*** REPRINT ***" in text
    assert "सीता शर्मा" in text
    ref = [ln for ln in t.lines if ln.double]
    assert ref and ref[0].text == "CK-261219-007" and ref[0].bold


@pytest.mark.parametrize("method,status,label", [
    (PaymentMethod.COD, PaymentStatus.COD_DUE, "Cash on Delivery - COD DUE Rs 620"),
    (PaymentMethod.KHALTI, PaymentStatus.PAID, "Khalti - PAID"),
    (PaymentMethod.FONEPAY, PaymentStatus.PENDING, "Fonepay QR - UNPAID"),
])
def test_payment_label(method, status, label) -> None:
    assert payment_label(sample_order(payment_method=method, payment_status=status)) == label


def test_note_newlines_flattened() -> None:
    text = ticket_to_text(_render(sample_order(note="line one\nline two\r\n")))
    assert "NOTE: line one line two" in text
