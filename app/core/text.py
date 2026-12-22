"""Builds customer-facing messages from the wording in data/messages.yaml (app.core.messages).

The wording lives in the YAML file so the owner can edit it; this module only assembles
the pieces (lines, totals, receipts) so layout stays consistent and testable.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.contracts import Option, OrderLine, OrderStatus, OrderView, PaymentMethod, PaymentStatus
from app.core.messages import t

if TYPE_CHECKING:
    from app.config import Settings
    from app.core.cart import PricedCart


def money(amount: int) -> str:
    """Rs 640 / Rs 1,250."""
    return f"Rs {amount:,}"


def clip(value: str, limit: int) -> str:
    """Cut to `limit` characters, ending with an ellipsis when cut."""
    value = value.strip()
    if len(value) <= limit:
        return value
    return value[: max(limit - 1, 0)].rstrip() + "…"


def join(*parts: str | None, sep: str = "\n") -> str:
    """Join the non-empty parts."""
    return sep.join(p for p in parts if p)


def para(*parts: str | None) -> str:
    """Join the non-empty parts as separate paragraphs (blank line between)."""
    return join(*parts, sep="\n\n")


def first_name(name: str | None) -> str:
    return name.split()[0] if name and name.strip() else ""


def method_title(method: PaymentMethod) -> str:
    return t(f"method_{method.value}")


def line(qty: int, name: str, amount: int) -> str:
    return t("line", qty=qty, item=name, amount=money(amount))


def line_short(qty: int, name: str) -> str:
    return t("line_short", qty=qty, item=name)


def _totals(subtotal: int, delivery_fee: int, total: int) -> list[str]:
    return [t("subtotal", amount=money(subtotal)),
            t("delivery", amount=money(delivery_fee)) if delivery_fee else t("delivery_free"),
            t("total", amount=money(total))]


# ---------------------------------------------------------------- welcome

def opening_line(settings: Settings, *, open_now: bool) -> str:
    from app.core.clock import opening_text

    hours = opening_text(settings)
    return t("hours_open", hours=hours) if open_now else t("hours_closed", hours=hours)


def delivery_line(settings: Settings) -> str:
    fee, free_above = settings.delivery_fee_npr, settings.free_delivery_above_npr
    if fee <= 0:
        return t("delivery_info_free")
    if free_above > 0:
        return t("delivery_info", fee=money(fee), free_above=money(free_above))
    return t("delivery_info_flat", fee=money(fee))


def greeting(settings: Settings, customer_name: str | None, *, open_now: bool = True) -> str:
    """Full welcome: hello, kitchen name, hours, delivery terms and what to do next."""
    name = first_name(customer_name)
    hello = t("hello_named", name=name) if name else t("hello")
    return para(join(hello, t("welcome", kitchen=settings.kitchen_name)),
                join(opening_line(settings, open_now=open_now), delivery_line(settings)),
                t("greeting_prompt"))


def home(prefix: str | None) -> str:
    """Short 'what next?' after something ended (cart cleared, cancelled ...)."""
    return para(prefix, t("home_prompt"))


# ---------------------------------------------------------------- cart and orders

def free_delivery_hint(subtotal: int, delivery_fee: int, free_above: int) -> str | None:
    if delivery_fee <= 0 or free_above <= 0 or subtotal >= free_above:
        return None
    return t("free_delivery_progress", amount=money(free_above - subtotal))


def cart_summary(priced: PricedCart, *, free_above: int = 0) -> str:
    if not priced.lines:
        return t("cart_empty")
    rows = [line(p.qty, p.item.name, p.line_total) for p in priced.lines]
    return para(join(t("cart_title"), *rows),
                join(*_totals(priced.subtotal, priced.delivery_fee, priced.total),
                     free_delivery_hint(priced.subtotal, priced.delivery_fee, free_above)))


def order_lines(lines: tuple[OrderLine, ...]) -> list[str]:
    return [line(ln.qty, ln.name, ln.line_total) for ln in lines]


def order_summary(order: OrderView) -> str:
    """Receipt block: ref, lines, totals, delivery details and note (payment is said around it)."""
    return para(join(t("order_ref", ref=order.order_ref), *order_lines(order.lines)),
                join(*_totals(order.subtotal, order.delivery_fee, order.total)),
                join(t("deliver_line", name=order.customer_name, phone=order.phone,
                       address=clip(order.address, 200)),
                     t("note_line", note=clip(order.note, 200)) if order.note else None))


def draft_summary(priced: PricedCart, *, name: str, phone: str, address: str,
                  method: PaymentMethod, note: str | None) -> str:
    """Order preview shown before the customer confirms."""
    rows = [line(p.qty, p.item.name, p.line_total) for p in priced.lines]
    return para(join(t("review_title"), *rows),
                join(*_totals(priced.subtotal, priced.delivery_fee, priced.total)),
                join(t("payment_line", method=method_title(method)),
                     t("deliver_line", name=name, phone=phone, address=clip(address, 200)),
                     t("note_line", note=clip(note, 200)) if note else None),
                t("review_prompt"))


def receipt_cod(order: OrderView) -> str:
    """Cash on Delivery: the order is confirmed right away."""
    return para(t("order_confirmed", name=first_name(order.customer_name)).replace("  ", " "),
                order_summary(order),
                join(t("cod_due", amount=money(order.total)), t("eta")),
                t("track_hint"))


def online_payment(order: OrderView) -> str:
    """eSewa / Khalti: summary, then the pay link (added by the channel as a button or URL)."""
    method = method_title(order.payment_method)
    return para(order_summary(order), t("online_pay", amount=money(order.total), method=method))


def pay_button(method: PaymentMethod) -> str:
    return clip(t("pay_button", method=method_title(method)), 20)


def fonepay_qr(order: OrderView) -> str:
    return t("fonepay_qr", amount=money(order.total), ref=order.order_ref)


def payment_options(methods: list[PaymentMethod]) -> list[Option]:
    return [Option(id=f"PAY:{m.value}", title=method_title(m)) for m in methods]


def status_update(order: OrderView) -> str:
    ref = order.order_ref
    s = order.status
    if s is OrderStatus.AWAITING_PAYMENT:
        return t("status_awaiting_payment", ref=ref, amount=money(order.total))
    if s is OrderStatus.OUT_FOR_DELIVERY and order.payment_status is PaymentStatus.COD_DUE:
        return t("status_out_for_delivery_cod", ref=ref, amount=money(order.total))
    if s in (OrderStatus.CONFIRMED, OrderStatus.PREPARING, OrderStatus.READY,
             OrderStatus.OUT_FOR_DELIVERY, OrderStatus.DELIVERED):
        return t(f"status_{s.value}", ref=ref)
    return t("status_cancelled", ref=ref)


def payment_received(order: OrderView) -> str:
    head = t("payment_received", amount=money(order.total),
             method=method_title(order.payment_method), name=first_name(order.customer_name))
    return para(head.replace("  ", " "), order_summary(order), t("eta"), t("track_hint"))


def payment_failed(order: OrderView, reason: str | None) -> str:
    why = f" ({clip(reason, 100)})" if reason else ""
    return t("payment_failed", ref=order.order_ref, reason=why)


def closed_now(settings: Settings) -> str:
    from app.core.clock import opening_text

    return t("closed_now", hours=opening_text(settings))


def generic_error() -> str:
    return t("generic_error")


def handoff(kitchen_phone: str | None, *, minutes: int = 30,
            closed_hours: str | None = None) -> str:
    body = (t("handoff_closed", hours=closed_hours) if closed_hours
            else t("handoff", minutes=minutes))
    return join(body, t("handoff_call", phone=kitchen_phone) if kitchen_phone else None)


def _contact(kitchen_phone: str | None) -> str:
    return t("contact_call", phone=kitchen_phone) if kitchen_phone else t("contact_staff")


def handoff_cancel(order: OrderView, kitchen_phone: str | None) -> str:
    return t("handoff_cancel", ref=order.order_ref, contact=_contact(kitchen_phone))


def handoff_cancel_claimed(order: OrderView, kitchen_phone: str | None) -> str:
    return t("handoff_cancel_claimed", ref=order.order_ref, contact=_contact(kitchen_phone))


def order_expired(order: OrderView) -> str:
    return t("order_expired", ref=order.order_ref)


# ---------------------------------------------------------------- conversation prompts

def help_text() -> str:
    return t("help")


def not_understood() -> str:
    return t("not_understood")


def cart_empty() -> str:
    return t("cart_empty")


def below_minimum(minimum: int, subtotal: int) -> str:
    return t("below_minimum", minimum=money(minimum), missing=money(minimum - subtotal))


def ask_name() -> str:
    return t("ask_name")


def ask_phone(name: str | None, wa_masked: str | None) -> str:
    thanks = t("thanks_name", name=first_name(name)) if first_name(name) else None
    ask = t("ask_phone_wa", masked=wa_masked) if wa_masked else t("ask_phone")
    return join(thanks, ask)


def ask_address() -> str:
    return t("ask_address")


def invalid_name() -> str:
    return t("invalid_name")


def invalid_phone() -> str:
    return t("invalid_phone")


def invalid_address() -> str:
    return t("invalid_address")


def choose_payment(total: int) -> str:
    return t("choose_payment", total=money(total))


def confirm_saved_details(name: str, phone: str, address: str) -> str:
    return t("saved_details", name=name, phone=phone, address=clip(address, 60))


def payment_claimed(order: OrderView) -> str:
    return t("payment_claimed", ref=order.order_ref)


def awaiting_payment_reminder(order: OrderView) -> str:
    return t("awaiting_payment", ref=order.order_ref, amount=money(order.total),
             method=method_title(order.payment_method))


def order_cancelled(order: OrderView) -> str:
    return t("order_cancelled", ref=order.order_ref)
