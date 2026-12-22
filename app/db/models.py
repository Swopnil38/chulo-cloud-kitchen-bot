"""ORM models (ARCHITECTURE section 4). Enum columns are stored as plain strings."""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.contracts import (
    Channel,
    OrderLine,
    OrderStatus,
    OrderView,
    PaymentMethod,
    PaymentStatus,
)
from app.db.base import Base, UTCDateTime


def _now() -> datetime:
    return datetime.now(UTC)


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("channel", "channel_user_id", name="uq_customer_channel"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel: Mapped[str] = mapped_column(String(16))
    channel_user_id: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now, onupdate=_now)


class ConversationSession(Base):
    __tablename__ = "sessions"
    __table_args__ = (UniqueConstraint("channel", "channel_user_id", name="uq_session_channel"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel: Mapped[str] = mapped_column(String(16))
    channel_user_id: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(32), default="idle")
    cart_json: Mapped[str] = mapped_column(Text, default="[]")
    context_json: Mapped[str] = mapped_column(Text, default="{}")
    last_options_json: Mapped[str] = mapped_column(Text, default="[]")
    last_inbound_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now)


class ProcessedMessage(Base):
    __tablename__ = "processed_messages"

    message_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    channel: Mapped[str] = mapped_column(String(16))
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_ref: Mapped[str] = mapped_column(String(24), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    channel: Mapped[str] = mapped_column(String(16))
    channel_user_id: Mapped[str] = mapped_column(String(64))
    customer_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(20))
    address: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtotal: Mapped[int] = mapped_column(Integer)
    delivery_fee: Mapped[int] = mapped_column(Integer)
    total: Mapped[int] = mapped_column(Integer)
    payment_method: Mapped[str] = mapped_column(String(16))
    payment_status: Mapped[str] = mapped_column(String(16), default=PaymentStatus.UNPAID.value)
    status: Mapped[str] = mapped_column(String(24), default=OrderStatus.AWAITING_PAYMENT.value)
    excel_written: Mapped[bool] = mapped_column(Boolean, default=False)
    print_count: Mapped[int] = mapped_column(Integer, default=0)
    print_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment_claimed: Mapped[bool] = mapped_column(Boolean, default=False)
    payment_alert: Mapped[str | None] = mapped_column(String(80), nullable=True)
    paid_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_message_id: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    age_check: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    discount: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    offer_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    deliver_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_printed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now)
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now)

    items: Mapped[list[OrderItem]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderItem.id",
        lazy="selectin",
    )
    payments: Mapped[list[Payment]] = relationship(
        back_populates="order", order_by="Payment.id", lazy="select",
    )

    def to_view(self) -> OrderView:
        return OrderView(
            id=self.id,
            order_ref=self.order_ref,
            channel=Channel(self.channel),
            channel_user_id=self.channel_user_id,
            customer_name=self.customer_name,
            phone=self.phone,
            address=self.address,
            note=self.note,
            lines=tuple(
                OrderLine(
                    item_code=i.item_code, name=i.name, unit_price=i.unit_price,
                    qty=i.qty, line_total=i.line_total,
                )
                for i in self.items
            ),
            subtotal=self.subtotal,
            delivery_fee=self.delivery_fee,
            total=self.total,
            payment_method=PaymentMethod(self.payment_method),
            payment_status=PaymentStatus(self.payment_status),
            status=OrderStatus(self.status),
            created_at=self.created_at,
            confirmed_at=self.confirmed_at,
            excel_written=bool(self.excel_written),
            print_count=self.print_count or 0,
            payment_claimed=bool(self.payment_claimed),
            payment_alert=self.payment_alert,
            print_error=self.print_error,
            paid_ref=self.paid_ref,
            age_check=bool(self.age_check),
            discount=self.discount or 0,
            offer_note=self.offer_note,
            deliver_at=self.deliver_at,
        )


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    item_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    unit_price: Mapped[int] = mapped_column(Integer)
    qty: Mapped[int] = mapped_column(Integer)
    line_total: Mapped[int] = mapped_column(Integer)

    order: Mapped[Order] = relationship(back_populates="items")


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (UniqueConstraint("provider", "provider_ref", name="uq_payment_provider_ref"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    provider: Mapped[str] = mapped_column(String(16))
    provider_ref: Mapped[str] = mapped_column(String(64))
    provider_txn_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    amount: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="initiated")
    raw_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    order: Mapped[Order] = relationship(back_populates="payments")


class OutboundLog(Base):
    __tablename__ = "outbound_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel: Mapped[str] = mapped_column(String(16), index=True)
    channel_user_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16))
    billable: Mapped[bool] = mapped_column(Boolean, default=False)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now, index=True)


class SchemaVersion(Base):
    __tablename__ = "schema_version"

    version: Mapped[int] = mapped_column(Integer, primary_key=True)


# ---------- web store accounts (phone + one-time code) ----------

class OtpChallenge(Base):
    """A login code sent (or, in test mode, shown) for one phone. Only a hash is stored."""

    __tablename__ = "otp_challenges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now, index=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


class CustomerLogin(Base):
    """A signed-in browser: the cookie holds a random token, the table only its hash."""

    __tablename__ = "customer_logins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now)


class CustomerAddress(Base):
    """Saved delivery addresses of a signed-in web customer."""

    __tablename__ = "customer_addresses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"),
                                             index=True)
    label: Mapped[str] = mapped_column(String(30), default="")
    address: Mapped[str] = mapped_column(Text)
    landmark: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now)
