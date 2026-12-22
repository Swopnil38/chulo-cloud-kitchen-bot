"""Shared types and protocols used across workstreams."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:  # avoid an import cycle; contracts never import app modules at runtime
    from app.core.menu import Menu


class Channel(StrEnum):
    MESSENGER = "messenger"
    INSTAGRAM = "instagram"
    WHATSAPP = "whatsapp"
    WEB = "web"        # the web store ("/"): customer id = their 10-digit phone
    CLI = "cli"


class ConvState(StrEnum):
    IDLE = "idle"
    BROWSE_CATEGORIES = "browse_categories"
    BROWSE_ITEMS = "browse_items"
    CHOOSE_QTY = "choose_qty"
    CART_REVIEW = "cart_review"
    EDIT_CART = "edit_cart"
    CONFIRM_DETAILS = "confirm_details"
    ASK_NAME = "ask_name"
    ASK_PHONE = "ask_phone"
    ASK_ADDRESS = "ask_address"
    CHOOSE_PAYMENT = "choose_payment"
    CONFIRM_ORDER = "confirm_order"
    AWAITING_PAYMENT = "awaiting_payment"
    ORDER_PLACED = "order_placed"


class OrderStatus(StrEnum):
    AWAITING_PAYMENT = "awaiting_payment"
    CONFIRMED = "confirmed"
    PREPARING = "preparing"
    READY = "ready"
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class PaymentMethod(StrEnum):
    COD = "cod"
    ESEWA = "esewa"
    KHALTI = "khalti"
    FONEPAY = "fonepay"


class PaymentStatus(StrEnum):
    UNPAID = "unpaid"
    PENDING = "pending"
    PAID = "paid"
    FAILED = "failed"
    COD_DUE = "cod_due"
    REFUNDED = "refunded"


class Intent(StrEnum):
    GREET = "greet"
    SHOW_MENU = "show_menu"
    ADD_ITEMS = "add_items"
    VIEW_CART = "view_cart"
    CHECKOUT = "checkout"
    FAQ = "faq"
    ORDER_STATUS = "order_status"
    HANDOFF = "handoff"
    CANCEL = "cancel"
    UNKNOWN = "unknown"


# ---------- messages ----------

@dataclass(frozen=True, slots=True)
class IncomingMessage:
    channel: Channel
    user_id: str
    message_id: str
    kind: Literal["text", "payload", "media", "unsupported"]
    text: str = ""
    payload: str | None = None
    media_id: str | None = None
    profile_name: str | None = None
    timestamp: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class Option:
    id: str                     # payload grammar, <= 64 ASCII chars
    title: str                  # <= 20 chars
    description: str | None = None  # <= 72 chars


@dataclass(frozen=True, slots=True)
class UrlButton:
    title: str                  # <= 20 chars
    url: str


@dataclass(slots=True)
class OutgoingMessage:
    text: str                   # <= 1000 chars
    options: list[Option] = field(default_factory=list)   # <= 10
    style: Literal["auto", "buttons", "list"] = "auto"
    list_button: str = "Choose"  # <= 20 chars, WhatsApp list button label
    header: str | None = None    # <= 60 chars
    footer: str | None = None    # <= 60 chars
    url_button: UrlButton | None = None
    image_path: str | None = None
    optional: bool = False       # may be dropped in WhatsApp lean mode


@dataclass(frozen=True, slots=True)
class SendResult:
    ok: bool
    status_code: int | None = None
    error: str | None = None
    api_calls: int = 1


# ---------- orders ----------

@dataclass(frozen=True, slots=True)
class OrderLine:
    item_code: str
    name: str
    unit_price: int
    qty: int
    line_total: int


@dataclass(frozen=True, slots=True)
class OrderView:
    id: int
    order_ref: str
    channel: Channel
    channel_user_id: str
    customer_name: str
    phone: str
    address: str
    note: str | None
    lines: tuple[OrderLine, ...]
    subtotal: int
    delivery_fee: int
    total: int
    payment_method: PaymentMethod
    payment_status: PaymentStatus
    status: OrderStatus
    created_at: datetime
    confirmed_at: datetime | None
    excel_written: bool = False
    print_count: int = 0
    payment_claimed: bool = False   # Fonepay: customer says paid
    payment_alert: str | None = None  # e.g. "DOUBLE PAYMENT - refund"; shown in red on the board
    print_error: str | None = None    # last print failure; None after a successful print
    paid_ref: str | None = None       # provider_ref of the payment that paid the order
    age_check: bool = False           # has liquor: the rider checks ID (18+) at the door
    discount: int = 0                 # web store offers, already taken off `total`
    offer_note: str | None = None     # "10% off Momo -44; Free delivery over Rs 1,200"
    deliver_at: datetime | None = None  # web store "schedule for later" (UTC); None = ASAP


@dataclass(frozen=True, slots=True)
class PaymentStart:
    messages: list[OutgoingMessage]
    confirmed_now: bool          # True only for COD (order already confirmed + sunk)


@dataclass(frozen=True, slots=True)
class SinkResult:
    excel_ok: bool
    printed: bool
    print_error: str | None = None   # stored by OrderService in orders.print_error
    excel_error: str | None = None   # logged; excel_written stays False and is retried


# ---------- NLU ----------

@dataclass(frozen=True, slots=True)
class NLUItem:
    code: str
    qty: int


@dataclass(frozen=True, slots=True)
class NLUContext:
    state: ConvState
    cart_codes: tuple[str, ...] = ()
    channel: Channel = Channel.CLI


@dataclass(frozen=True, slots=True)
class NLUResult:
    intent: Intent
    items: tuple[NLUItem, ...] = ()
    answer: str | None = None
    source: Literal["llm", "keyword", "static"] = "static"


# ---------- integration protocols ----------

class NLU(Protocol):
    async def understand(self, text: str, ctx: NLUContext) -> NLUResult: ...
    def reload_menu(self, menu: Menu) -> None: ...   # called by Container.reload_menu


class Notifier(Protocol):
    async def send(self, channel: Channel, user_id: str,
                   messages: list[OutgoingMessage]) -> bool: ...


class OrderSink(Protocol):
    async def on_order_confirmed(self, order: OrderView) -> SinkResult: ...
    async def reprint(self, order: OrderView) -> SinkResult: ...
    async def retry_excel(self, order: OrderView) -> bool: ...


class PaymentService(Protocol):
    def available_methods(self) -> list[PaymentMethod]: ...
    async def start(self, order: OrderView) -> PaymentStart: ...
    async def reconcile(self) -> None: ...          # periodic job, every 60 s
