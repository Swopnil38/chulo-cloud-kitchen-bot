"""Order service: creation, confirm-exactly-once, payment events and status changes."""
from __future__ import annotations

import json
import logging
from collections.abc import Callable, Collection
from datetime import date, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.contracts import (
    Channel,
    ConvState,
    Notifier,
    OrderSink,
    OrderStatus,
    OrderView,
    OutgoingMessage,
    PaymentMethod,
    PaymentStatus,
    SinkResult,
)
from app.core import text
from app.core.cart import Cart
from app.core.clock import local_day_bounds_utc, to_local, utcnow
from app.core.locks import user_lock
from app.core.menu import Menu
from app.db import repo
from app.db.models import ConversationSession, Order, OrderItem, Payment

log = logging.getLogger(__name__)

DOUBLE_PAYMENT_ALERT = "DOUBLE PAYMENT - refund"
PAID_ONLINE_ALERT = "PAID ONLINE - do not collect cash"
REFUND_ALERT = "CANCELLED AFTER PAYMENT - refund"
UNPAID_STATES = (PaymentStatus.UNPAID, PaymentStatus.PENDING, PaymentStatus.FAILED)
FINAL_STATUSES = (OrderStatus.DELIVERED, OrderStatus.CANCELLED)
ACTIVE_CONFIRMED = (OrderStatus.CONFIRMED, OrderStatus.PREPARING, OrderStatus.READY,
                    OrderStatus.OUT_FOR_DELIVERY)


class InvalidTransition(ValueError):
    pass


class OrderNotFound(LookupError):
    pass


ALLOWED: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.AWAITING_PAYMENT: {OrderStatus.CONFIRMED, OrderStatus.CANCELLED},
    OrderStatus.CONFIRMED: {OrderStatus.PREPARING, OrderStatus.CANCELLED},
    OrderStatus.PREPARING: {OrderStatus.READY, OrderStatus.CANCELLED},
    OrderStatus.READY: {OrderStatus.OUT_FOR_DELIVERY, OrderStatus.DELIVERED,
                        OrderStatus.CANCELLED},
    OrderStatus.OUT_FOR_DELIVERY: {OrderStatus.DELIVERED},
    OrderStatus.DELIVERED: set(),
    OrderStatus.CANCELLED: set(),
}


def is_unpaid_awaiting(view: OrderView) -> bool:
    return view.status is OrderStatus.AWAITING_PAYMENT and view.payment_status in UNPAID_STATES


class OrderService:
    def __init__(self, *, settings: Settings, session_factory: sessionmaker, menu: Menu,
                 sink: OrderSink, notifier: Notifier,
                 clock: Callable[[], datetime] = utcnow) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.menu = menu
        self.sink = sink
        self.notifier = notifier
        self.clock = clock
        # Payment methods offered after a failed payment. The container points this at
        # PaymentService.available_methods once the payment service exists.
        self.methods_provider: Callable[[], list[PaymentMethod]] = (
            settings.enabled_payment_methods
        )

    # ------------------------------------------------------------------ helpers

    def _load(self, db: Session, order_id: int) -> Order:
        order = db.get(Order, order_id)
        if order is None:
            raise OrderNotFound(f"order {order_id} not found")
        return order

    def _require(self, order_id: int) -> OrderView:
        view = self.get(order_id)
        if view is None:
            raise OrderNotFound(f"order {order_id} not found")
        return view

    def _move_session_if_pending(self, db: Session, view: OrderView, state: ConvState,
                                 options: list[dict[str, str]] | None = None) -> bool:
        """Move the customer's session only if it is waiting on this order."""
        sess = db.scalar(select(ConversationSession).where(
            ConversationSession.channel == str(view.channel),
            ConversationSession.channel_user_id == view.channel_user_id))
        if sess is None:
            return False
        try:
            ctx = json.loads(sess.context_json or "{}")
        except ValueError:
            ctx = {}
        if ctx.get("pending_order_id") != view.id:
            return False
        if state is not ConvState.CHOOSE_PAYMENT:
            ctx.pop("pending_order_id", None)
        sess.state = state.value
        sess.context_json = json.dumps(ctx)
        sess.last_options_json = json.dumps(options or [])
        sess.updated_at = self.clock()
        return True

    async def _notify(self, view: OrderView, messages: list[OutgoingMessage]) -> None:
        try:
            await self.notifier.send(view.channel, view.channel_user_id, messages)
        except Exception:
            log.exception("notify failed for order %s", view.order_ref)

    def _apply_sink_result(self, order_id: int, result: SinkResult) -> OrderView:
        now = self.clock()
        with self.session_factory() as db, db.begin():
            order = self._load(db, order_id)
            if result.excel_ok:
                order.excel_written = True
            elif result.excel_error:
                log.warning("excel write failed for %s: %s", order.order_ref, result.excel_error)
            if result.printed:
                order.print_count = (order.print_count or 0) + 1
                order.last_printed_at = now
                order.print_error = None
            elif result.print_error:
                order.print_error = result.print_error[:500]
            order.updated_at = now
            return order.to_view()

    # ------------------------------------------------------------------ creation and reads

    def create_order(self, *, channel: Channel, user_id: str, cart: Cart,
                     name: str, phone: str, address: str, note: str | None,
                     method: PaymentMethod, source_message_id: str | None = None,
                     discount: int = 0, offer_note: str | None = None,
                     delivery_fee: int | None = None,
                     deliver_at: datetime | None = None) -> OrderView:
        """`discount`, `delivery_fee` and `deliver_at` come from the web store's quote
        (offers, scheduled delivery); chat orders leave them at their defaults."""
        priced = cart.price(self.menu, self.settings)
        fee = priced.delivery_fee if delivery_fee is None else delivery_fee
        discount = max(0, min(discount, priced.subtotal))
        if not priced.lines:
            raise ValueError("cannot create an order from an empty cart")
        last_exc: IntegrityError | None = None
        for _attempt in range(3):
            try:
                with self.session_factory() as db, db.begin():
                    if source_message_id:
                        existing = db.scalar(select(Order).where(
                            Order.source_message_id == source_message_id))
                        if existing is not None:
                            return existing.to_view()
                    customer = repo.get_or_create_customer(db, channel, user_id)
                    customer.name, customer.phone, customer.address = name, phone, address
                    now = self.clock()
                    ref = repo.next_order_ref(db, self.settings.order_prefix,
                                              to_local(now, self.settings.timezone).date())
                    order = Order(
                        order_ref=ref, customer_id=customer.id, channel=str(channel),
                        channel_user_id=user_id, customer_name=name, phone=phone,
                        address=address, note=note or None, subtotal=priced.subtotal,
                        delivery_fee=fee, total=priced.subtotal - discount + fee,
                        payment_method=method.value, payment_status=PaymentStatus.UNPAID.value,
                        status=OrderStatus.AWAITING_PAYMENT.value, excel_written=False,
                        print_count=0, payment_claimed=False,
                        source_message_id=source_message_id, created_at=now, updated_at=now,
                        age_check=any(p.item.is_liquor for p in priced.lines),
                        discount=discount, offer_note=(offer_note or None) and offer_note[:300],
                        deliver_at=deliver_at,
                    )
                    order.items = [
                        OrderItem(item_code=p.item.code, name=p.item.name,
                                  unit_price=p.item.price, qty=p.qty, line_total=p.line_total)
                        for p in priced.lines
                    ]
                    db.add(order)
                    db.flush()
                    view = order.to_view()
                log.info("order %s created (%s, Rs %d)", view.order_ref, method, view.total)
                return view
            except IntegrityError as exc:  # order_ref or source_message_id race: retry
                last_exc = exc
                log.warning("order insert conflict, retrying: %s", exc.orig)
        assert last_exc is not None
        raise last_exc

    def reload_menu(self, menu: Menu) -> None:
        self.menu = menu

    def get(self, order_id: int) -> OrderView | None:
        with self.session_factory() as db:
            order = db.get(Order, order_id)
            return order.to_view() if order else None

    def get_by_ref(self, order_ref: str) -> OrderView | None:
        with self.session_factory() as db:
            order = db.scalar(select(Order).where(Order.order_ref == order_ref))
            return order.to_view() if order else None

    def get_by_source(self, source_message_id: str) -> OrderView | None:
        """The order created from one inbound message (or one tap-to-order link)."""
        with self.session_factory() as db:
            order = db.scalar(select(Order).where(
                Order.source_message_id == source_message_id))
            return order.to_view() if order else None

    def list_for_phone(self, phone: str, limit: int = 20) -> list[OrderView]:
        """Newest orders placed with this mobile number, on any channel (web Orders tab)."""
        with self.session_factory() as db:
            rows = db.scalars(select(Order).where(Order.phone == phone)
                              .order_by(Order.created_at.desc(), Order.id.desc()).limit(limit))
            return [o.to_view() for o in rows]

    def latest_for_user(self, channel: Channel, user_id: str) -> OrderView | None:
        with self.session_factory() as db:
            order = db.scalar(select(Order).where(
                Order.channel == str(channel), Order.channel_user_id == user_id,
            ).order_by(Order.id.desc()).limit(1))
            return order.to_view() if order else None

    def list_board(self, local_day: date) -> list[OrderView]:
        """All non-final orders plus final ones updated on `local_day`."""
        start, end = local_day_bounds_utc(local_day, self.settings.timezone)
        finals = [s.value for s in FINAL_STATUSES]
        with self.session_factory() as db:
            rows = db.scalars(select(Order).where(
                (Order.status.not_in(finals))
                | ((Order.updated_at >= start) & (Order.updated_at < end))
            ).order_by(Order.created_at, Order.id)).all()
            return [o.to_view() for o in rows]

    def today_stats(self) -> tuple[int, int]:
        """(count, revenue) of today's confirmed, non-cancelled orders (Kathmandu day)."""
        day = to_local(self.clock(), self.settings.timezone).date()
        start, end = local_day_bounds_utc(day, self.settings.timezone)
        with self.session_factory() as db:
            count, revenue = db.execute(select(func.count(Order.id), func.sum(Order.total)).where(
                Order.created_at >= start, Order.created_at < end,
                Order.confirmed_at.is_not(None),
                Order.status != OrderStatus.CANCELLED.value,
            )).one()
        return int(count or 0), int(revenue or 0)

    # ------------------------------------------------------------------ confirmation

    async def confirm_cod(self, order_id: int) -> OrderView:
        with self.session_factory() as db, db.begin():
            order = self._load(db, order_id)
            if order.status == OrderStatus.CANCELLED.value:
                raise InvalidTransition(f"order {order.order_ref} is cancelled")
            if order.confirmed_at is None:
                order.payment_method = PaymentMethod.COD.value
                if order.payment_status != PaymentStatus.PAID.value:
                    order.payment_status = PaymentStatus.COD_DUE.value
                order.updated_at = self.clock()
        return await self._confirm(order_id)

    async def _confirm(self, order_id: int) -> OrderView:
        """Confirm once; only the caller whose UPDATE hits a row runs the sink."""
        now = self.clock()
        with self.session_factory() as db, db.begin():
            result = db.execute(
                update(Order)
                .where(Order.id == order_id, Order.confirmed_at.is_(None),
                       Order.status != OrderStatus.CANCELLED.value)
                .values(status=OrderStatus.CONFIRMED.value, confirmed_at=now, updated_at=now)
                .execution_options(synchronize_session=False)
            )
            won = result.rowcount == 1
            view = self._load(db, order_id).to_view()
        if not won:
            return view
        log.info("order %s confirmed", view.order_ref)
        try:
            sink_result = await self.sink.on_order_confirmed(view)
        except Exception as exc:  # the sink must never break the order
            log.exception("sink failed for %s", view.order_ref)
            sink_result = SinkResult(excel_ok=False, printed=False, print_error=str(exc),
                                     excel_error=str(exc))
        return self._apply_sink_result(order_id, sink_result)

    # ------------------------------------------------------------------ payment events

    async def mark_paid(self, order_id: int, *, method: PaymentMethod,
                        payment_ref: str, notify: bool = True) -> OrderView:
        first = self._require(order_id)
        async with user_lock(first.channel, first.channel_user_id):
            action = "paid"
            with self.session_factory() as db, db.begin():
                order = self._load(db, order_id)
                if order.paid_ref == payment_ref:
                    action = "noop"
                elif (order.payment_status == PaymentStatus.PAID.value
                      or order.status == OrderStatus.CANCELLED.value):
                    action = "alert"
                    order.payment_alert = DOUBLE_PAYMENT_ALERT
                    order.updated_at = self.clock()
                    log.error("order %s: payment %s (%s) after %s - refund needed",
                              order.order_ref, payment_ref, method,
                              "cancel" if order.status == OrderStatus.CANCELLED.value
                              else f"payment {order.paid_ref}")
                else:
                    if order.payment_method != method.value:
                        log.info("order %s paid by %s instead of %s", order.order_ref,
                                 method, order.payment_method)
                        order.payment_method = method.value
                    if (order.confirmed_at is not None
                            and order.payment_status == PaymentStatus.COD_DUE.value):
                        order.payment_alert = PAID_ONLINE_ALERT
                    order.payment_status = PaymentStatus.PAID.value
                    order.paid_ref = payment_ref
                    order.updated_at = self.clock()
                view = order.to_view()
            if action != "paid":
                return view
            view = await self._confirm(order_id)
            with self.session_factory() as db, db.begin():
                self._move_session_if_pending(db, view, ConvState.ORDER_PLACED)
            if notify:
                await self._notify(view, [OutgoingMessage(text=text.payment_received(view))])
            return view

    async def mark_payment_failed(self, order_id: int, *, payment_ref: str | None = None,
                                  reason: str | None = None, notify: bool = True) -> OrderView:
        first = self._require(order_id)
        async with user_lock(first.channel, first.channel_user_id):
            with self.session_factory() as db, db.begin():
                order = self._load(db, order_id)
                view = order.to_view()
                if (order.payment_status == PaymentStatus.PAID.value
                        or order.confirmed_at is not None
                        or order.status != OrderStatus.AWAITING_PAYMENT.value):
                    return view
                if payment_ref is not None:
                    # only the newest attempt of that provider may fail the order: Khalti
                    # reuses an older open session, so newer rows of other methods can exist
                    row = db.scalar(select(Payment).where(Payment.order_id == order_id,
                                                          Payment.provider_ref == payment_ref)
                                    .limit(1))
                    latest = None if row is None else db.scalar(
                        select(Payment).where(Payment.order_id == order_id,
                                              Payment.provider == row.provider)
                        .order_by(Payment.id.desc()).limit(1))
                    if latest is None or latest.provider_ref != payment_ref:
                        return view
                order.payment_status = PaymentStatus.FAILED.value
                order.payment_claimed = False
                order.updated_at = self.clock()
                view = order.to_view()
                options = text.payment_options(self.methods_provider())
                self._move_session_if_pending(
                    db, view, ConvState.CHOOSE_PAYMENT,
                    [{"id": o.id, "title": o.title} for o in options])
            log.info("order %s payment failed: %s", view.order_ref, reason or "-")
            if notify:
                await self._notify(view, [OutgoingMessage(
                    text=text.payment_failed(view, reason), options=options)])
            return view

    def set_payment_pending(self, order_id: int) -> None:
        with self.session_factory() as db, db.begin():
            order = self._load(db, order_id)
            if order.payment_status in (PaymentStatus.UNPAID.value, PaymentStatus.FAILED.value):
                order.payment_status = PaymentStatus.PENDING.value
                order.updated_at = self.clock()

    def set_payment_claimed(self, order_id: int) -> None:
        with self.session_factory() as db, db.begin():
            order = self._load(db, order_id)
            if order.status == OrderStatus.AWAITING_PAYMENT.value:
                order.payment_claimed = True
                order.updated_at = self.clock()

    def clear_payment_alert(self, order_id: int) -> None:
        with self.session_factory() as db, db.begin():
            order = self._load(db, order_id)
            order.payment_alert = None
            order.updated_at = self.clock()

    def change_method(self, order_id: int, method: PaymentMethod) -> OrderView:
        with self.session_factory() as db, db.begin():
            order = self._load(db, order_id)
            if (order.status != OrderStatus.AWAITING_PAYMENT.value
                    or order.payment_status not in [s.value for s in UNPAID_STATES]):
                raise InvalidTransition(f"order {order.order_ref} is no longer awaiting payment")
            order.payment_method = method.value
            order.payment_status = PaymentStatus.UNPAID.value
            order.payment_claimed = False
            order.updated_at = self.clock()
            return order.to_view()

    async def expire_unpaid(self, *, older_than_minutes: int,
                            keep_order_ids: Collection[int] = ()) -> int:
        """Cancel unpaid, unclaimed orders older than the timeout.

        `keep_order_ids`: orders with a payment attempt still in progress (the customer is on
        the wallet page, or the provider still says pending); they are left alone.
        """
        cutoff = self.clock() - timedelta(minutes=older_than_minutes)
        keep = set(keep_order_ids)
        unpaid = [s.value for s in UNPAID_STATES]

        def _match(stmt):  # same filter for the scan and the per-order re-check
            return stmt.where(Order.status == OrderStatus.AWAITING_PAYMENT.value,
                              Order.payment_status.in_(unpaid),
                              Order.payment_claimed.is_(False),
                              Order.created_at < cutoff)

        with self.session_factory() as db:
            candidates = db.execute(_match(select(Order.id, Order.channel,
                                                  Order.channel_user_id))).all()
        count = 0
        for order_id, channel, user_id in candidates:
            if order_id in keep:
                continue
            async with user_lock(Channel(channel), user_id):
                with self.session_factory() as db, db.begin():
                    order = db.scalar(_match(select(Order)).where(Order.id == order_id))
                    if order is None:
                        continue
                    order.status = OrderStatus.CANCELLED.value
                    order.updated_at = self.clock()
                    view = order.to_view()
                    self._move_session_if_pending(db, view, ConvState.IDLE)
                log.info("order %s expired (unpaid)", view.order_ref)
                await self._notify(view, [OutgoingMessage(text=text.order_expired(view))])
                count += 1
        return count

    # ------------------------------------------------------------------ kitchen actions

    async def set_status(self, order_id: int, status: OrderStatus,
                         *, notify: bool = True) -> OrderView:
        if status is OrderStatus.CANCELLED:
            return await self.cancel(order_id, notify=notify)
        current = self._require(order_id)
        if status not in ALLOWED[current.status]:
            raise InvalidTransition(f"{current.status} -> {status} is not allowed")
        if status is OrderStatus.CONFIRMED:
            view = await self._confirm(order_id)
        else:
            with self.session_factory() as db, db.begin():
                order = self._load(db, order_id)
                if OrderStatus(order.status) is not current.status:
                    raise InvalidTransition("order changed meanwhile, reload the board")
                order.status = status.value
                if status is OrderStatus.DELIVERED and \
                        order.payment_status == PaymentStatus.COD_DUE.value:
                    order.payment_status = PaymentStatus.PAID.value
                    order.paid_ref = order.paid_ref or "cash"
                order.updated_at = self.clock()
                view = order.to_view()
        log.info("order %s -> %s", view.order_ref, status)
        if notify and status in self.settings.notify_statuses(view.channel):
            await self._notify(view, [OutgoingMessage(text=text.status_update(view),
                                                      optional=True)])
        return view

    async def cancel(self, order_id: int, *, reason: str | None = None,
                     notify: bool = True) -> OrderView:
        with self.session_factory() as db, db.begin():
            order = self._load(db, order_id)
            current = OrderStatus(order.status)
            if current is OrderStatus.CANCELLED:
                return order.to_view()
            if OrderStatus.CANCELLED not in ALLOWED[current]:
                raise InvalidTransition(f"{current} orders cannot be cancelled")
            order.status = OrderStatus.CANCELLED.value
            if order.payment_status == PaymentStatus.PAID.value and order.paid_ref != "cash":
                order.payment_alert = REFUND_ALERT
            order.updated_at = self.clock()
            view = order.to_view()
            self._move_session_if_pending(db, view, ConvState.IDLE)
        if view.payment_alert == REFUND_ALERT:
            log.error("order %s cancelled after online payment - refund due", view.order_ref)
        log.info("order %s cancelled (%s)", view.order_ref, reason or "-")
        if notify:
            await self._notify(view, [OutgoingMessage(text=text.status_update(view))])
        return view

    async def reprint(self, order_id: int) -> SinkResult:
        view = self._require(order_id)
        try:
            result = await self.sink.reprint(view)
        except Exception as exc:
            log.exception("reprint failed for %s", view.order_ref)
            result = SinkResult(excel_ok=False, printed=False, print_error=str(exc))
        # reprint never touches Excel: keep excel_written as it is
        self._apply_sink_result(order_id, SinkResult(excel_ok=False, printed=result.printed,
                                                     print_error=result.print_error))
        return result

    async def retry_pending_excel(self) -> int:
        """Retry the Excel write for confirmed orders not yet written. Returns successes."""
        with self.session_factory() as db:
            rows = db.scalars(select(Order).where(Order.confirmed_at.is_not(None),
                                                  Order.excel_written.is_(False))
                              .order_by(Order.id)).all()
            views = [o.to_view() for o in rows]
        done = 0
        for view in views:
            try:
                ok = await self.sink.retry_excel(view)
            except Exception:
                log.exception("excel retry failed for %s", view.order_ref)
                ok = False
            if ok:
                with self.session_factory() as db, db.begin():
                    self._load(db, view.id).excel_written = True
                done += 1
        return done
