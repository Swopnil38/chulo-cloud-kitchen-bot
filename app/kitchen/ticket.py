"""Kitchen ticket rendering: a pure function from an order to fixed-width lines."""
from __future__ import annotations

import textwrap
from dataclasses import dataclass
from typing import Literal

from app.contracts import OrderView, PaymentMethod, PaymentStatus
from app.core.clock import to_local

Align = Literal["left", "center", "right"]

METHOD_LABEL = {
    PaymentMethod.COD: "Cash on Delivery",
    PaymentMethod.ESEWA: "eSewa",
    PaymentMethod.KHALTI: "Khalti",
    PaymentMethod.FONEPAY: "Fonepay QR",
}

CHANNEL_LABEL = {"whatsapp": "WhatsApp", "messenger": "Messenger", "instagram": "Instagram",
                 "web": "Web", "cli": "Test chat"}
RIDER_LIQUOR_NOTE = "LIQUOR - CHECK ID"   # ASCII: cheap printers have no en dash


@dataclass(frozen=True, slots=True)
class TicketLine:
    text: str
    bold: bool = False
    double: bool = False        # double width+height (ESC/POS); text width halves
    align: Align = "left"


@dataclass(frozen=True, slots=True)
class Ticket:
    order_ref: str
    lines: tuple[TicketLine, ...]
    columns: int


def payment_label(order: OrderView) -> str:
    if order.payment_status is PaymentStatus.PAID:
        state = "PAID"
    elif order.payment_status is PaymentStatus.COD_DUE:
        state = f"COD DUE Rs {order.total:,}"
    else:
        state = "UNPAID"
    return f"{METHOD_LABEL[order.payment_method]} - {state}"


def _wrap(text: str, width: int, indent: str = "") -> list[str]:
    text = " ".join(text.split())  # newlines / control whitespace -> single spaces
    if not text:
        return []
    return textwrap.wrap(text, width=width, subsequent_indent=indent,
                         break_long_words=True, break_on_hyphens=False) or [text[:width]]


def _two_col(left: str, right: str, width: int) -> list[str]:
    """`left .... right`, wrapping the left part if needed; right stays on the first line."""
    room = max(width - len(right) - 1, 8)
    parts = _wrap(left, room, indent="    ")
    if not parts:
        parts = [""]
    first = parts[0].ljust(width - len(right)) + right
    return [first[:width]] + [p[:width] for p in parts[1:]]


def render_ticket(order: OrderView, *, kitchen_name: str, columns: int, tz: str,
                  reprint: bool = False) -> Ticket:
    w = max(int(columns), 24)
    half = w // 2
    rule = "-" * w
    out: list[TicketLine] = []

    def add(text: str = "", **kw: object) -> None:
        out.append(TicketLine(text, **kw))  # type: ignore[arg-type]

    for part in _wrap(kitchen_name, w):
        add(part, bold=True, align="center")
    if reprint:
        add("*** REPRINT ***", bold=True, align="center")
    add(rule)
    add(order.order_ref[:half], bold=True, double=True, align="center")
    when = to_local(order.confirmed_at or order.created_at, tz)
    add(when.strftime("%Y-%m-%d %H:%M"), align="center")
    add(f"via {CHANNEL_LABEL.get(order.channel.value, order.channel.value)}", align="center")
    if order.deliver_at is not None:
        add(rule)
        at = to_local(order.deliver_at, tz)
        add(f"DELIVER AT {at:%H:%M}", bold=True, double=True, align="center")
        add("Scheduled order: cook for this time", align="center")
    if order.age_check:
        add(rule)
        add(RIDER_LIQUOR_NOTE, bold=True, align="center")
        add("Rider: see ID, customer must be 18+", align="center")
    add(rule)
    for line in order.lines:
        for t in _two_col(f"{line.qty} x {line.name}", f"{line.line_total:,}", w):
            add(t, bold=t.startswith(f"{line.qty} x "))
    if order.note:
        add(rule)
        for t in _wrap(f"NOTE: {order.note}", w, indent="      "):
            add(t, bold=True)
    add(rule)
    for t in _two_col("Subtotal", f"{order.subtotal:,}", w):
        add(t)
    if order.discount:
        for t in _two_col("Offer discount", f"-{order.discount:,}", w):
            add(t)
    for t in _two_col("Delivery", f"{order.delivery_fee:,}" if order.delivery_fee else "Free", w):
        add(t)
    for t in _two_col("TOTAL (Rs)", f"{order.total:,}", w):
        add(t, bold=True)
    add(rule)
    for t in _wrap(payment_label(order), w):
        add(t, bold=True)
    add(rule)
    for t in _wrap(order.customer_name, w):
        add(t, bold=True)
    add(order.phone[:w])
    for t in _wrap(order.address, w):
        add(t)
    add(rule)
    add("")
    return Ticket(order_ref=order.order_ref, lines=tuple(out), columns=w)


def ticket_to_text(ticket: Ticket) -> str:
    """Plain monospace text, every line <= columns (double lines are centred at half width)."""
    rows: list[str] = []
    for line in ticket.lines:
        width = ticket.columns
        text = line.text[:width]
        if line.align == "center":
            text = text.center(width).rstrip()
        elif line.align == "right":
            text = text.rjust(width)
        rows.append(text)
    return "\n".join(rows) + "\n"
