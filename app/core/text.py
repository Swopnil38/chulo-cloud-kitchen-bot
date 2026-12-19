"""All customer-facing copy, so tone stays consistent and testable."""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.contracts import Option, OrderStatus, OrderView, PaymentMethod, PaymentStatus

if TYPE_CHECKING:
    from app.config import Settings
    from app.core.cart import PricedCart

METHOD_TITLES: dict[PaymentMethod, str] = {
    PaymentMethod.COD: "Cash on Delivery",
    PaymentMethod.ESEWA: "eSewa",
    PaymentMethod.KHALTI: "Khalti",
    PaymentMethod.FONEPAY: "Fonepay QR",
}

PAYMENT_STATUS_TEXT: dict[PaymentStatus, str] = {
    PaymentStatus.UNPAID: "unpaid",
    PaymentStatus.PENDING: "payment pending",
    PaymentStatus.PAID: "paid",
    PaymentStatus.FAILED: "payment failed",
    PaymentStatus.COD_DUE: "pay on delivery",
    PaymentStatus.REFUNDED: "refunded",
}


def money(amount: int) -> str:
    """Rs 640 / Rs 1,250."""
    return f"Rs {amount:,}"


def clip(value: str, limit: int) -> str:
    """Cut to `limit` characters, ending with an ellipsis when cut."""
    value = value.strip()
    if len(value) <= limit:
        return value
    return value[: max(limit - 1, 0)].rstrip() + "…"


def _line(qty: int, name: str, amount: int) -> str:
    return f"{qty} x {name} - {money(amount)}"


def greeting(kitchen_name: str, customer_name: str | None) -> str:
    who = f" {customer_name.split()[0]}" if customer_name and customer_name.strip() else ""
    return (f"Namaste{who}! Welcome to {kitchen_name}. "
            "Tap *View Menu* or just type what you want, e.g. *2 chicken momo*.")


def order_summary(order: OrderView) -> str:
    """Multi-line: ref, lines, totals, payment, address."""
    parts = [f"Order *{order.order_ref}*"]
    parts += [_line(ln.qty, ln.name, ln.line_total) for ln in order.lines]
    parts.append(f"Subtotal: {money(order.subtotal)}")
    parts.append(f"Delivery: {money(order.delivery_fee) if order.delivery_fee else 'Free'}")
    parts.append(f"*Total: {money(order.total)}*")
    parts.append(f"Payment: {METHOD_TITLES[order.payment_method]} "
                 f"({PAYMENT_STATUS_TEXT[order.payment_status]})")
    parts.append(f"Deliver to: {order.customer_name}, {order.phone}, {clip(order.address, 200)}")
    if order.note:
        parts.append(f"Note: {clip(order.note, 200)}")
    return "\n".join(parts)


def cart_summary(priced: PricedCart) -> str:
    if not priced.lines:
        return "Your cart is empty."
    parts = ["*Your cart*"]
    parts += [_line(p.qty, p.item.name, p.line_total) for p in priced.lines]
    parts.append(f"Subtotal: {money(priced.subtotal)}")
    parts.append(f"Delivery: {money(priced.delivery_fee) if priced.delivery_fee else 'Free'}")
    parts.append(f"*Total: {money(priced.total)}*")
    return "\n".join(parts)


def draft_summary(priced: PricedCart, *, name: str, phone: str, address: str,
                  method: PaymentMethod, note: str | None) -> str:
    """Order preview shown before the customer taps Confirm."""
    parts = ["Please check your order:", cart_summary(priced).replace("*Your cart*\n", "", 1)]
    parts.append(f"Payment: {METHOD_TITLES[method]}")
    parts.append(f"Deliver to: {name}, {phone}, {clip(address, 200)}")
    if note:
        parts.append(f"Note: {clip(note, 200)}")
    parts.append("Type a note (e.g. *less spicy*) or tap *Confirm order*.")
    return "\n".join(parts)


def payment_options(methods: list[PaymentMethod]) -> list[Option]:
    return [Option(id=f"PAY:{m.value}", title=METHOD_TITLES[m]) for m in methods]


def status_update(order: OrderView) -> str:
    ref = f"*{order.order_ref}*"
    s = order.status
    if s is OrderStatus.AWAITING_PAYMENT:
        return f"Order {ref} is waiting for payment of {money(order.total)}."
    if s is OrderStatus.CONFIRMED:
        return f"Order {ref} is confirmed. Our kitchen will start cooking soon."
    if s is OrderStatus.PREPARING:
        return f"Your order {ref} is being prepared in the kitchen."
    if s is OrderStatus.READY:
        return f"Your order {ref} is ready and will leave the kitchen soon."
    if s is OrderStatus.OUT_FOR_DELIVERY:
        if order.payment_status is PaymentStatus.COD_DUE:
            return (f"Your order {ref} is out for delivery. "
                    f"Please keep {money(order.total)} ready.")
        return f"Your order {ref} is out for delivery. It will reach you soon."
    if s is OrderStatus.DELIVERED:
        return f"Order {ref} has been delivered. Dhanyabad! Enjoy your meal."
    return f"Order {ref} was cancelled. Type *menu* to order again."


def payment_received(order: OrderView) -> str:
    return (f"Payment of {money(order.total)} received. Dhanyabad! "
            f"Your order is confirmed.\n\n{order_summary(order)}")


def payment_failed(order: OrderView, reason: str | None) -> str:
    why = f" ({clip(reason, 100)})" if reason else ""
    return (f"Payment for order *{order.order_ref}* was not completed{why}. "
            "Please choose a payment method to try again.")


def closed_now(settings: Settings) -> str:
    from app.core.clock import opening_text

    return (f"Sorry, we are closed right now. We take orders {opening_text(settings)}. "
            "You can still browse the menu.")


def generic_error() -> str:
    return "Sorry, something went wrong. Type *menu* to start again."


def handoff(kitchen_phone: str | None) -> str:
    if kitchen_phone:
        return (f"Our staff will reply here soon. For anything urgent please call "
                f"{kitchen_phone}. Type *menu* any time to order again.")
    return "Our staff will reply here soon. Type *menu* any time to order again."


def handoff_cancel(order: OrderView, kitchen_phone: str | None) -> str:
    call = f"please call {kitchen_phone}" if kitchen_phone else "please contact our staff"
    return f"Your order *{order.order_ref}* is already confirmed. To change or cancel it {call}."


def handoff_cancel_claimed(order: OrderView, kitchen_phone: str | None) -> str:
    call = f"please call {kitchen_phone}" if kitchen_phone else "please contact our staff"
    return (f"You told us you paid for order *{order.order_ref}*, so our staff are checking "
            f"it. To cancel it {call}.")


def order_expired(order: OrderView) -> str:
    return (f"Order *{order.order_ref}* was cancelled because payment was not received. "
            "Type *menu* to order again.")


# ---------- extra copy used by the conversation engine ----------

def help_text() -> str:
    return ("Tap the buttons or type: *menu*, *cart*, *status*, *cancel* or *staff*. "
            "You can also type an order like *2 chicken momo and 1 coke*.")


def not_understood() -> str:
    return "Sorry, I didn't get that."


def cart_empty() -> str:
    return "Your cart is empty."


def below_minimum(minimum: int, subtotal: int) -> str:
    return (f"Minimum order is {money(minimum)}. "
            f"Please add {money(minimum - subtotal)} more.")


def ask_name() -> str:
    return "Please send your *name* for delivery."


def ask_phone(name: str | None, wa_masked: str | None) -> str:
    hello = f"Thanks {name.split()[0]}. " if name else ""
    if wa_masked:
        return (f"{hello}Please send your *mobile number* (98XXXXXXXX), "
                f"or tap *Use this number* for {wa_masked}.")
    return f"{hello}Please send your *mobile number* (98XXXXXXXX)."


def ask_address() -> str:
    return ("Send your full delivery address with a landmark, "
            "e.g. *Baneshwor, near Everest Bank*.")


def invalid_name() -> str:
    return "Please send a valid name (letters only, e.g. *Sita Sharma*)."


def invalid_phone() -> str:
    return "Please send a valid Nepali mobile number, e.g. *98XXXXXXXX*."


def invalid_address() -> str:
    return "Please send a longer address with area and landmark (at least 8 characters)."


def choose_payment(total: int) -> str:
    return f"How would you like to pay? Total: *{money(total)}*."


def confirm_saved_details(name: str, phone: str, address: str) -> str:
    return f"Deliver to {name}, {phone}, {clip(address, 200)}?"


def payment_claimed(order: OrderView) -> str:
    return (f"Thanks! Our staff will check your payment for order *{order.order_ref}* "
            "and confirm shortly.")


def awaiting_payment_reminder(order: OrderView) -> str:
    return (f"Order *{order.order_ref}* is waiting for payment of {money(order.total)} by "
            f"{METHOD_TITLES[order.payment_method]}.")


def order_cancelled(order: OrderView) -> str:
    return f"Order *{order.order_ref}* cancelled."
