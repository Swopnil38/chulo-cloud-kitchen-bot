"""Conversation engine: deterministic per-customer state machine with NLU fallback."""
from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.contracts import (
    NLU,
    Channel,
    ConvState,
    IncomingMessage,
    Intent,
    NLUContext,
    NLUResult,
    Option,
    OrderStatus,
    OrderView,
    OutgoingMessage,
    PaymentMethod,
    PaymentService,
)
from app.core import text
from app.core.budget import MessageBudget
from app.core.cart import MAX_LINES, MAX_QTY, Cart, CartFullError
from app.core.clock import is_open, opening_text, utcnow
from app.core.liquor import LiquorState, liquor_state
from app.core.menu import Menu, MenuItem, normalize
from app.core.messages import t
from app.core.orders import ACTIVE_CONFIRMED, OrderService, is_unpaid_awaiting
from app.core.validators import (
    clean_address,
    clean_name,
    clean_note,
    mask_phone,
    normalize_np_phone,
    parse_option_index,
    parse_quantity,
    phone_from_wa_id,
)
from app.core.weborder import WebOrderError, WebOrderRequest, link_url, make_token
from app.db import repo

log = logging.getLogger(__name__)

# ---- engine rules (ARCHITECTURE section 6) ----
MAX_MESSAGES = 2
MAX_OPTIONS = 10
MAX_TITLE = 20
MAX_DESCRIPTION = 72
MAX_TEXT = 1000
MAX_ID = 64
MAX_INBOUND_TEXT = 1000

FLOW_KEYS = ("category", "qty_item", "qty_mode", "draft_name", "draft_phone", "draft_address",
             "method", "note")

GLOBAL_COMMANDS: dict[str, str] = {
    "menu": "menu", "khana": "menu", "show menu": "menu", "food menu": "menu",
    "menu please": "menu", "menu dekhau": "menu", "menu pathau": "menu",
    "cart": "cart", "basket": "cart", "my cart": "cart", "view cart": "cart",
    "cancel": "cancel", "reset": "cancel", "restart": "cancel", "cancel order": "cancel",
    "start over": "cancel",
    "help": "help", "madat": "help",
    "status": "status", "order status": "status", "my order": "status",
    "where is my order": "status",
    "staff": "handoff", "human": "handoff", "call": "handoff", "talk to staff": "handoff",
    "call me": "handoff", "agent": "handoff",
    "link": "link", "order link": "link", "order page": "link", "order online": "link",
    "web": "link", "website": "link",
}
GREETING_WORDS = {"hi", "hello", "hey", "hlo", "helo", "namaste", "namaskar", "k cha", "ke cha",
                  "good morning", "good afternoon", "good evening", "hii", "hiii"}
YES_WORDS = {"yes", "y", "ok", "okay", "confirm", "confirm order", "ho", "hajur", "huncha",
             "thik cha", "yes please", "sure"}
CHANGE_WORDS = {"change", "change method", "other method", "change payment", "another method"}
PAID_WORDS = {"paid", "i have paid", "i paid", "payment done", "done", "tirisake", "tiriyo"}
CHECKOUT_WORDS = {"checkout", "check out", "place order", "order now"}
# replies that are clearly not a name when the bot asks for one
NOT_NAMES = CHECKOUT_WORDS | GREETING_WORDS | CHANGE_WORDS | PAID_WORDS | {
    "yes", "y", "ok", "okay", "no", "sure", "confirm", "next", "back", "skip"}


class EngineRuleError(AssertionError):
    """An outgoing message breaks the channel-independent engine rules."""


def check_messages(msgs: list[OutgoingMessage]) -> list[str]:
    """Return every rule violation (empty list = OK)."""
    problems: list[str] = []
    if len(msgs) > MAX_MESSAGES:
        problems.append(f"{len(msgs)} messages > {MAX_MESSAGES}")
    for m in msgs:
        if len(m.text) > MAX_TEXT:
            problems.append(f"text {len(m.text)} chars > {MAX_TEXT}")
        if len(m.options) > MAX_OPTIONS:
            problems.append(f"{len(m.options)} options > {MAX_OPTIONS}")
        for o in m.options:
            if len(o.title) > MAX_TITLE:
                problems.append(f"title {o.title!r} > {MAX_TITLE}")
            if o.description is not None and len(o.description) > MAX_DESCRIPTION:
                problems.append(f"description of {o.id!r} > {MAX_DESCRIPTION}")
            if len(o.id) > MAX_ID or not o.id.isascii():
                problems.append(f"bad option id {o.id!r}")
    return problems


@dataclass
class _Work:
    """In-memory working copy of one customer's session while a message is handled."""

    msg: IncomingMessage
    now: datetime
    state: ConvState
    cart: Cart
    ctx: dict[str, Any]
    last_options: list[dict[str, str]]
    saved_name: str | None = None
    saved_phone: str | None = None
    saved_address: str | None = None
    display_name: str | None = None
    notes: list[str] = field(default_factory=list)

    def clear_flow(self) -> None:
        for key in FLOW_KEYS:
            self.ctx.pop(key, None)


class _Duplicate(Exception):
    pass


def _opt(id_: str, title: str, description: str | None = None) -> Option:
    return Option(id=id_, title=text.clip(title, MAX_TITLE),
                  description=text.clip(description, MAX_DESCRIPTION) if description else None)


def _join(*parts: str | None) -> str:
    """Prefix + body as separate paragraphs, so each reads on its own."""
    return "\n\n".join(p for p in parts if p)


class ConversationEngine:
    def __init__(self, *, settings: Settings, session_factory: sessionmaker, menu: Menu,
                 nlu: NLU, payments: PaymentService, orders: OrderService,
                 budget: MessageBudget, clock: Callable[[], datetime] = utcnow) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.menu = menu
        self.nlu = nlu
        self.payments = payments
        self.orders = orders
        self.budget = budget
        self.clock = clock

    def reload_menu(self, menu: Menu) -> None:
        self.menu = menu

    # ================================================================== entry point

    async def handle(self, msg: IncomingMessage) -> list[OutgoingMessage]:
        try:
            now = self.clock()
            work = self._load(msg, now)
            if work is None:
                return []
            msgs = await self._process(work)
            self._check(msgs)
            if not self._save(work, msgs):
                return []
            return msgs
        except Exception:
            log.exception("engine failed on %s message %s", msg.channel, msg.message_id)
            try:
                self._reset_after_error(msg)
            except Exception:
                log.exception("could not reset session after error")
            return [OutgoingMessage(text=text.generic_error())]

    def _check(self, msgs: list[OutgoingMessage]) -> None:
        problems = check_messages(msgs)
        if problems:
            if self.settings.app_env == "dev":
                raise EngineRuleError("; ".join(problems))
            log.error("engine rule violation: %s", "; ".join(problems))

    # ================================================================== persistence

    def _load(self, msg: IncomingMessage, now: datetime) -> _Work | None:
        with self.session_factory() as db, db.begin():
            if repo.is_processed(db, msg.message_id):
                log.info("duplicate message %s ignored", msg.message_id)
                return None
            customer = repo.get_or_create_customer(db, msg.channel, msg.user_id,
                                                   display_name=msg.profile_name)
            sess = repo.get_or_create_session(db, msg.channel, msg.user_id)
            try:
                state = ConvState(sess.state)
            except ValueError:
                state = ConvState.IDLE
            try:
                ctx = json.loads(sess.context_json or "{}")
                last_options = json.loads(sess.last_options_json or "[]")
            except ValueError:
                ctx, last_options = {}, []
            work = _Work(
                msg=msg, now=now, state=state, cart=Cart.from_json(sess.cart_json),
                ctx=ctx if isinstance(ctx, dict) else {},
                last_options=last_options if isinstance(last_options, list) else [],
                saved_name=customer.name, saved_phone=customer.phone,
                saved_address=customer.address, display_name=customer.display_name,
            )
            updated = sess.updated_at or now
        idle = now - updated
        if (work.state not in (ConvState.IDLE, ConvState.AWAITING_PAYMENT)
                and idle > timedelta(minutes=self.settings.session_timeout_minutes)):
            log.info("session %s:%s timed out in %s", msg.channel, msg.user_id, work.state)
            work.state = ConvState.IDLE
            work.clear_flow()
            work.last_options = []
        if work.state is not ConvState.AWAITING_PAYMENT and idle > timedelta(hours=24):
            work.cart.clear()
        return work

    def _save(self, work: _Work, msgs: list[OutgoingMessage]) -> bool:
        options = next((m.options for m in reversed(msgs) if m.options), [])
        msg = work.msg
        try:
            with self.session_factory() as db, db.begin():
                if not repo.claim_message_id(db, msg.message_id, msg.channel):
                    raise _Duplicate
                sess = repo.get_or_create_session(db, msg.channel, msg.user_id)
                sess.state = work.state.value
                sess.cart_json = work.cart.to_json()
                sess.context_json = json.dumps(work.ctx)
                sess.last_options_json = json.dumps([{"id": o.id, "title": o.title}
                                                     for o in options])
                sess.updated_at = work.now
                repo.touch_inbound(db, msg.channel, msg.user_id, work.now)
        except _Duplicate:
            log.info("message %s was handled concurrently; reply dropped", msg.message_id)
            return False
        return True

    def _reset_after_error(self, msg: IncomingMessage) -> None:
        with self.session_factory() as db, db.begin():
            if not repo.claim_message_id(db, msg.message_id, msg.channel):
                raise _Duplicate
            sess = repo.get_or_create_session(db, msg.channel, msg.user_id)
            try:
                ctx = json.loads(sess.context_json or "{}")
            except ValueError:
                ctx = {}
            for key in FLOW_KEYS:
                ctx.pop(key, None)
            if sess.state != ConvState.AWAITING_PAYMENT.value:
                sess.state = ConvState.IDLE.value
            sess.context_json = json.dumps(ctx)
            sess.last_options_json = "[]"
            now = self.clock()
            sess.updated_at = now
            # the customer did write to us: open the 24 h window so the apology can be sent
            repo.touch_inbound(db, msg.channel, msg.user_id, now)

    # ================================================================== dispatch

    async def _process(self, w: _Work) -> list[OutgoingMessage]:
        msg = w.msg
        if w.state is ConvState.ORDER_PLACED:
            w.state = ConvState.IDLE

        handoff_until = w.ctx.get("handoff_until")
        if handoff_until:
            try:
                active = datetime.fromisoformat(handoff_until) > w.now
            except (TypeError, ValueError):
                active = False
            if active and not self._is_menu_request(msg):
                return []
            w.ctx.pop("handoff_until", None)
            w.ctx.pop("handoff_since", None)

        if msg.kind == "payload" and msg.payload:
            return await self._on_payload(w, msg.payload.strip())
        if msg.kind == "media":
            return await self._on_media(w)
        body = (msg.text or "").strip()[:MAX_INBOUND_TEXT]
        if msg.kind == "unsupported" or not body:
            return [await self._prompt(w, t("text_only"))]

        command = GLOBAL_COMMANDS.get(normalize(body))
        if command:
            return await self._on_command(w, command)

        # typed numbers in CHOOSE_QTY are quantities, never option indexes
        if w.state is not ConvState.CHOOSE_QTY and body in ("0", "०"):
            if any(o.get("id") == "NAV:back" for o in w.last_options):
                return await self._back(w)
            return self._show_categories(w)
        if w.state is not ConvState.CHOOSE_QTY and w.last_options:
            idx = parse_option_index(body, len(w.last_options))
            if idx is not None:
                return await self._on_payload(w, str(w.last_options[idx].get("id", "")))

        handled = await self._state_text(w, body)
        if handled is not None:
            return handled
        return await self._on_nlu(w, body)

    def _is_menu_request(self, msg: IncomingMessage) -> bool:
        if msg.kind == "payload":
            return (msg.payload or "").strip() == "MENU"
        return GLOBAL_COMMANDS.get(normalize(msg.text or "")) == "menu"

    async def _on_command(self, w: _Work, command: str) -> list[OutgoingMessage]:
        if command == "menu":
            return self._with_link(w, self._show_categories(w))
        if command == "link" and self.settings.web_order_for(w.msg.channel):
            return self._with_link(w, [], force=True)
        if command == "cart":
            return self._to_cart(w)
        if command == "cancel":
            return await self._cancel(w)
        if command == "status":
            return self._status(w)
        if command == "handoff":
            return self._handoff(w)
        if w.state is ConvState.IDLE:
            return [OutgoingMessage(text=text.help_text(), options=self._home_options(w),
                                    style="buttons")]
        return [await self._prompt(w, text.help_text())]

    async def _on_payload(self, w: _Work, payload: str) -> list[OutgoingMessage]:
        kind, _, arg = payload.partition(":")
        if kind == "MENU":
            return self._with_link(w, self._show_categories(w))
        if kind == "CAT":
            return self._open_category(w, arg)
        if kind == "ITEM":
            return self._choose_item(w, arg)
        if kind == "QTY":
            return self._apply_qty(w, int(arg) if arg.isdigit() else None)
        if kind == "NAV" and arg == "back":
            return await self._back(w)
        if kind == "CART":
            if arg == "view":
                return self._to_cart(w)
            if arg == "add_more":
                return self._show_categories(w)
            if arg == "edit":
                return self._edit_cart(w)
            if arg == "checkout":
                return await self._checkout(w)
            if arg == "clear":
                return self._clear_cart(w)
        if kind == "LINE":
            return self._edit_line(w, arg)
        if kind == "DETAILS":
            if arg == "use_saved":
                return await self._use_saved(w)
            if arg == "change":
                return self._ask_name(w)
            if arg == "new_address":
                return self._new_address(w)
        if kind == "PHONE" and arg == "use_wa":
            return await self._use_wa_phone(w)
        if kind == "PAY":
            return await self._pay(w, arg)
        if kind == "CONFIRM":
            if arg == "yes":
                return await self._confirm_yes(w)
            if arg == "edit":
                return self._to_cart(w)
            if arg == "payment":
                return await self._pay(w, "change")
        if kind == "PAID":
            return await self._claim_paid(w)
        if kind == "AGE":
            return await self._age_answer(w, arg == "yes")
        if kind == "STATUS":
            return self._status(w)
        if kind == "HANDOFF":
            return self._handoff(w)
        log.info("unknown payload %r in %s", payload, w.state)
        return [await self._prompt(w, text.not_understood())]

    async def _state_text(self, w: _Work, body: str) -> list[OutgoingMessage] | None:
        """The current state's own parser; None means 'not mine, try NLU'."""
        norm = normalize(body)
        s = w.state
        if s is ConvState.IDLE and norm in GREETING_WORDS:
            return self._with_link(w, [self._greeting_msg(w)])
        if s is ConvState.CHOOSE_QTY:
            raw = body.strip()
            qty = 0 if raw == "0" else parse_quantity(body)
            if qty is not None:
                return self._apply_qty(w, qty)
            if raw.isdigit():
                return self._apply_qty(w, int(raw))
            if norm.isdigit():  # "-3", "+3", "#3": never guess a quantity
                return self._apply_qty(w, None)
            return None
        if s is ConvState.CART_REVIEW and norm in CHECKOUT_WORDS:
            return await self._checkout(w)
        if s is ConvState.CONFIRM_DETAILS:
            if norm in YES_WORDS:
                return await self._use_saved(w)
            if norm in CHANGE_WORDS or norm == "no":
                return self._ask_name(w)
            if norm in {"new address", "new", "address", "change address"}:
                return self._new_address(w)
            return None
        if s is ConvState.ASK_NAME:
            name = None if norm in NOT_NAMES else clean_name(body)
            if name is None:
                return None
            w.ctx["draft_name"] = name
            return self._ask_phone(w)
        if s is ConvState.ASK_PHONE:
            phone = normalize_np_phone(body)
            if phone is None:
                return None
            w.ctx["draft_phone"] = phone
            return self._ask_address(w)
        if s is ConvState.ASK_ADDRESS:
            address = clean_address(body)
            if address is None:
                return None
            w.ctx["draft_address"] = address
            return self._choose_payment(w)
        if s is ConvState.CONFIRM_ORDER:
            if norm in YES_WORDS:
                return await self._confirm_yes(w)
            if norm in {"edit", "edit cart", "change order"}:
                return self._to_cart(w)
            if norm in CHANGE_WORDS:
                return await self._pay(w, "change")
            note = clean_note(body)
            if note is None:
                return None
            w.ctx["note"] = note
            return [self._confirm_order_msg(w, t("note_saved", note=text.clip(note, 100)))]
        if s is ConvState.AWAITING_PAYMENT:
            if norm in CHANGE_WORDS:
                return await self._pay(w, "change")
            if norm in PAID_WORDS:
                return await self._claim_paid(w)
        return None

    async def _on_nlu(self, w: _Work, body: str) -> list[OutgoingMessage]:
        ctx = NLUContext(state=w.state, cart_codes=tuple(ln.code for ln in w.cart.lines),
                         channel=w.msg.channel)
        try:
            result = await self.nlu.understand(body, ctx)
        except Exception:
            log.exception("NLU failed")
            result = NLUResult(intent=Intent.UNKNOWN)
        intent = result.intent
        if intent is Intent.GREET:
            if w.state is ConvState.IDLE:
                return self._with_link(w, [self._greeting_msg(w)])
            return [await self._prompt(w, t("hello"))]
        if intent is Intent.SHOW_MENU:
            return self._with_link(w, self._show_categories(w))
        if intent is Intent.ADD_ITEMS:
            handled = await self._add_items(w, result)
            if handled is not None:
                return handled
        elif intent is Intent.VIEW_CART:
            return self._to_cart(w)
        elif intent is Intent.CHECKOUT:
            return await self._checkout(w)
        elif intent is Intent.FAQ and result.answer:
            prompt = await self._prompt(w)
            return [OutgoingMessage(text=text.clip(result.answer, 600), options=prompt.options,
                                    style=prompt.style, list_button=prompt.list_button)]
        elif intent is Intent.ORDER_STATUS:
            return self._status(w)
        elif intent is Intent.HANDOFF:
            return self._handoff(w)
        elif intent is Intent.CANCEL:
            return await self._cancel(w)
        return [await self._unknown(w)]

    async def _unknown(self, w: _Work) -> OutgoingMessage:
        hints = {
            ConvState.ASK_NAME: text.invalid_name(),
            ConvState.ASK_PHONE: text.invalid_phone(),
            ConvState.ASK_ADDRESS: text.invalid_address(),
        }
        if w.state is ConvState.IDLE:
            # a fresh hello gets the welcome; a reply to options we showed gets an apology
            return self._greeting_msg(w, text.not_understood() if w.last_options else None)
        return await self._prompt(w, hints.get(w.state, text.not_understood()))

    # ================================================================== tap-to-order link

    def _with_link(self, w: _Work, msgs: list[OutgoingMessage], *,
                   force: bool = False) -> list[OutgoingMessage]:
        """Put the personal order-page link before a welcome or menu (WEB_ORDER_ENABLED).

        Sent again only when the last one is past half its life, so tapping "View menu" right
        after the welcome does not repeat it; *link* always sends a fresh one.
        """
        if not self.settings.web_order_for(w.msg.channel) or len(msgs) >= MAX_MESSAGES:
            return msgs
        minutes = max(self.settings.web_order_link_minutes, 1)
        if not force:
            try:
                last = datetime.fromisoformat(w.ctx.get("web_link_at", ""))
            except (TypeError, ValueError):
                last = None
            if last is not None and w.now - last < timedelta(minutes=minutes / 2):
                return msgs
        token = make_token(self.settings, w.msg.channel, w.msg.user_id, w.now)
        w.ctx["web_link_at"] = w.now.isoformat()
        valid = (t("web_order_hours", hours=minutes // 60) if minutes % 60 == 0
                 else t("web_order_minutes", minutes=minutes))
        link = OutgoingMessage(text=t("web_order_link", url=link_url(self.settings, token),
                                      valid=valid))
        return [link, *msgs]

    async def place_web_order(self, req: WebOrderRequest) -> tuple[OrderView, bool,
                                                                    list[OutgoingMessage]]:
        """Place the order a customer built on the tap-to-order page.

        Runs the chat's own checkout under the caller's per-user lock: the same opening-hours,
        minimum, availability and payment-method rules, the same confirm-once order creation
        and payment start, and the customer's chat session ends where a chat order would
        (ORDER_PLACED, or AWAITING_PAYMENT with the order pending), so *status* and *cancel*
        work as usual. Returns (order, created_now, messages for the chat). One link places
        one order: a repeat returns the first order with created_now False.
        """
        link = req.link
        existing = self.orders.get_by_source(link.source_id)
        if existing is not None:
            return existing, False, []
        now = self.clock()
        msg = IncomingMessage(channel=link.channel, user_id=link.user_id,
                              message_id=link.source_id, kind="payload", payload="WEB:order",
                              timestamp=now)
        w = self._load(msg, now)
        if w is None:   # this link's attempt was handled already but made no order
            raise WebOrderError({"form": t("web_order_failed")})
        cart = Cart()
        unavailable: list[str] = []
        for code, qty in req.quantities.items():
            item = self.menu.get_item(code)
            if item is None or not item.available or item.is_liquor:
                # liquor needs the age check: the web store or the chat, not this page
                unavailable.append(item.name if item else code)
                continue
            if qty <= 0:
                continue
            try:
                cart.add(code, min(qty, MAX_QTY))
            except CartFullError:
                raise WebOrderError({"form": t("cart_full", max=MAX_LINES)}) from None
        if unavailable:
            raise WebOrderError({"form": t("items_removed", items=", ".join(unavailable))})
        if cart.is_empty():
            raise WebOrderError({"form": t("web_order_empty")})
        if not is_open(now, self.settings):
            raise WebOrderError({"form": text.closed_now(self.settings)})
        priced = cart.price(self.menu, self.settings)
        if priced.subtotal < self.settings.min_order_npr:
            raise WebOrderError({"form": text.below_minimum(self.settings.min_order_npr,
                                                            priced.subtotal)})
        if req.method not in self._methods():
            raise WebOrderError({"method": t("pay_method_unavailable")})

        await self._replace_pending_order(w)
        w.cart = cart
        w.clear_flow()
        w.ctx.update(draft_name=req.name, draft_phone=req.phone, draft_address=req.address,
                     method=req.method.value)
        if req.note:
            w.ctx["note"] = req.note
        w.state = ConvState.CONFIRM_ORDER
        msgs = await self._confirm_yes(w)
        order = self.orders.get_by_source(link.source_id)
        if order is None:   # a checkout rule changed between the checks above and now
            log.warning("web order %s not placed for %s:%s", link.nonce, link.channel,
                        link.user_id)
            raise WebOrderError({"form": t("web_order_failed")})
        self._check(msgs)
        self._save(w, msgs)
        log.info("order %s placed from the order page", order.order_ref)
        return order, True, msgs

    # ================================================================== prompts

    async def _prompt(self, w: _Work, prefix: str | None = None) -> OutgoingMessage:
        """The current state's prompt (one message), optionally prefixed."""
        s = w.state
        if s is ConvState.BROWSE_CATEGORIES:
            return self._categories_msg(w, prefix)
        if s is ConvState.BROWSE_ITEMS:
            cat = w.ctx.get("category")
            if cat and self.menu.available_items(cat):
                return self._items_msg(w, cat, prefix)
            w.state = ConvState.BROWSE_CATEGORIES
            return self._categories_msg(w, prefix)
        if s is ConvState.CHOOSE_QTY:
            item = self.menu.get_item(w.ctx.get("qty_item", ""))
            if item is not None:
                return self._qty_msg(w, item, prefix)
            w.state = ConvState.BROWSE_CATEGORIES
            return self._categories_msg(w, prefix)
        if s is ConvState.CART_REVIEW:
            return self._to_cart(w, prefix)[0]
        if s is ConvState.EDIT_CART:
            return self._edit_cart(w, prefix)[0]
        if s is ConvState.CONFIRM_DETAILS:
            return self._confirm_details_msg(w, prefix)
        if s is ConvState.ASK_NAME:
            return OutgoingMessage(text=_join(prefix, text.ask_name()))
        if s is ConvState.ASK_PHONE:
            return self._ask_phone(w, prefix)[0]
        if s is ConvState.ASK_ADDRESS:
            return OutgoingMessage(text=_join(prefix, text.ask_address()))
        if s is ConvState.CHOOSE_PAYMENT:
            return self._choose_payment(w, prefix)[0]
        if s is ConvState.CONFIRM_ORDER:
            return self._confirm_order_msg(w, prefix)
        if s is ConvState.AWAITING_PAYMENT:
            return await self._awaiting_msg(w, prefix)
        w.state = ConvState.IDLE
        return self._greeting_msg(w, prefix)

    def _home_options(self, w: _Work) -> list[Option]:
        options = [_opt("MENU", t("opt_menu"))]
        if not w.cart.is_empty():
            options.append(_opt("CART:view", t("opt_cart")))
        if self.orders.latest_for_user(w.msg.channel, w.msg.user_id) is not None:
            options.append(_opt("STATUS", t("opt_status")))
        if len(options) < 3:
            options.append(_opt("HANDOFF", t("opt_staff")))
        return options

    def _greeting_msg(self, w: _Work, prefix: str | None = None) -> OutgoingMessage:
        """Full welcome on a fresh hello; a short 'what next?' after a prefix."""
        if prefix:
            body = text.home(prefix)
        else:
            body = text.greeting(self.settings, w.saved_name or w.display_name,
                                 open_now=is_open(w.now, self.settings))
        return OutgoingMessage(text=body, options=self._home_options(w), style="buttons")

    def _categories_msg(self, w: _Work, prefix: str | None = None) -> OutgoingMessage:
        options: list[Option] = []
        for cat in self._categories(w):
            items = self.menu.available_items(cat.id)
            cheapest = min(i.price for i in items)
            options.append(_opt(f"CAT:{cat.id}", cat.title,
                                t("category_row", count=len(items),
                                  price=text.money(cheapest))))
        if not w.cart.is_empty() and len(options) < MAX_OPTIONS:
            priced = w.cart.price(self.menu, self.settings)
            options.append(_opt("CART:view", t("opt_view_cart"),
                                t("view_cart_row", count=priced.item_count,
                                  total=text.money(priced.subtotal))))
        return OutgoingMessage(text=_join(prefix, t("menu_text")), options=options,
                               style="list", list_button=t("menu_list_button"),
                               header=t("menu_header"))

    @staticmethod
    def _item_row(item: MenuItem) -> str:
        marker = t("veg_marker") if item.veg else t("nonveg_marker")
        if item.description:
            return t("item_row", marker=marker, price=text.money(item.price),
                     description=item.description)
        return t("item_row_short", marker=marker, price=text.money(item.price))

    def _items_msg(self, w: _Work, category_id: str,
                   prefix: str | None = None) -> OutgoingMessage:
        cat = self.menu.get_category(category_id)
        title = cat.title if cat else t("menu_header")
        options = [_opt(f"ITEM:{item.code}", item.name, self._item_row(item))
                   for item in self.menu.available_items(category_id)[:MAX_OPTIONS - 1]]
        options.append(_opt("NAV:back", t("opt_back"), t("back_to_categories")))
        return OutgoingMessage(text=_join(prefix, t("items_text")),
                               options=options, style="list",
                               list_button=t("items_list_button"),
                               header=text.clip(title, 60))

    def _qty_msg(self, w: _Work, item: MenuItem, prefix: str | None = None) -> OutgoingMessage:
        if w.ctx.get("qty_mode") == "set":
            body = t("qty_set", item=item.name, qty=w.cart.qty_of(item.code))
            options = [_opt("QTY:1", "1"), _opt("QTY:2", "2"), _opt("QTY:0", t("opt_remove"))]
        else:
            body = t("qty_add", item=item.name, price=text.money(item.price))
            options = [_opt("QTY:1", "1"), _opt("QTY:2", "2"), _opt("QTY:3", "3")]
        return OutgoingMessage(text=_join(prefix, body), options=options, style="buttons")

    def _confirm_details_msg(self, w: _Work, prefix: str | None = None) -> OutgoingMessage:
        body = text.confirm_saved_details(w.saved_name or "", w.saved_phone or "",
                                          w.saved_address or "")
        return OutgoingMessage(text=_join(prefix, body), style="buttons",
                               options=[_opt("DETAILS:use_saved", t("opt_same_address")),
                                        _opt("DETAILS:new_address", t("opt_new_address")),
                                        _opt("DETAILS:change", t("opt_change_details"))])

    def _confirm_order_msg(self, w: _Work, prefix: str | None = None) -> OutgoingMessage:
        priced = w.cart.price(self.menu, self.settings)
        try:
            method = PaymentMethod(w.ctx.get("method", ""))
        except ValueError:
            method = PaymentMethod.COD
        body = text.draft_summary(priced, name=w.ctx.get("draft_name", ""),
                                  phone=w.ctx.get("draft_phone", ""),
                                  address=w.ctx.get("draft_address", ""),
                                  method=method, note=w.ctx.get("note"))
        options = [_opt("CONFIRM:yes", t("opt_confirm")), _opt("CONFIRM:edit", t("opt_edit_cart"))]
        if len(self._methods()) > 1:
            options.append(_opt("CONFIRM:payment", t("opt_change_payment")))
        return OutgoingMessage(text=text.clip(_join(prefix, body), MAX_TEXT), style="buttons",
                               options=options)

    async def _awaiting_msg(self, w: _Work, prefix: str | None = None) -> OutgoingMessage:
        order = self._pending_order(w)
        if order is None or not is_unpaid_awaiting(order):
            w.ctx.pop("pending_order_id", None)
            w.state = ConvState.IDLE
            return self._greeting_msg(w, prefix)
        reminder = text.awaiting_payment_reminder(order)
        if order.payment_method in (PaymentMethod.ESEWA, PaymentMethod.KHALTI):
            try:
                start = await self.payments.start(order)
                if start.messages:
                    first = start.messages[0]
                    first.text = text.clip(_join(prefix, reminder, first.text), MAX_TEXT)
                    return first
            except Exception:
                log.exception("could not rebuild pay link for %s", order.order_ref)
        options = [_opt("PAY:change", t("opt_other_method"))]
        if order.payment_method is PaymentMethod.FONEPAY:
            options.insert(0, _opt("PAID:fonepay", t("opt_paid")))
        return OutgoingMessage(text=_join(prefix, reminder), options=options, style="buttons")

    # ================================================================== transitions

    def _show_categories(self, w: _Work, prefix: str | None = None) -> list[OutgoingMessage]:
        w.state = ConvState.BROWSE_CATEGORIES
        for key in ("category", "qty_item", "qty_mode"):
            w.ctx.pop(key, None)
        return [self._categories_msg(w, prefix)]

    def _open_category(self, w: _Work, category_id: str) -> list[OutgoingMessage]:
        if not self.menu.available_items(category_id):
            return self._show_categories(w, t("category_unavailable"))
        cat = self.menu.get_category(category_id)
        if cat is not None and cat.is_liquor:
            blocked = self._liquor_gate(w, f"CAT:{category_id}")
            if blocked is not None:
                return blocked
        w.state = ConvState.BROWSE_ITEMS
        w.ctx["category"] = category_id
        return [self._items_msg(w, category_id)]

    def _choose_item(self, w: _Work, code: str) -> list[OutgoingMessage]:
        item = self.menu.get_item(code)
        if item is None or not item.available:
            return self._show_categories(w, t("item_unavailable"))
        if item.is_liquor:
            blocked = self._liquor_gate(w, f"ITEM:{code}")
            if blocked is not None:
                return blocked
        w.state = ConvState.CHOOSE_QTY
        w.ctx.update(category=item.category_id, qty_item=item.code, qty_mode="add")
        return [self._qty_msg(w, item)]

    def _apply_qty(self, w: _Work, qty: int | None) -> list[OutgoingMessage]:
        code = w.ctx.get("qty_item")
        if w.state is not ConvState.CHOOSE_QTY or not code:
            return self._show_categories(w, t("choose_item_first"))
        item = self.menu.get_item(code)
        if item is None or not item.available:
            return self._show_categories(w, t("item_unavailable"))
        mode = w.ctx.get("qty_mode", "add")
        low = 0 if mode == "set" else 1
        if qty is None or not low <= qty <= 20:
            return [self._qty_msg(w, item, t("qty_invalid", low=low, high=20))]
        for key in ("qty_item", "qty_mode"):
            w.ctx.pop(key, None)
        if mode == "set":
            if qty == 0:
                w.cart.remove(code)
                return self._to_cart(w, t("removed", item=item.name))
            w.cart.set_qty(code, qty)
            return self._to_cart(w, t("updated", qty=qty, item=item.name))
        before = w.cart.qty_of(code)
        try:
            w.cart.add(code, qty)
        except CartFullError:
            return self._to_cart(w, t("cart_full", max=MAX_LINES))
        return self._to_cart(w, self._added_text(w, code, item.name, qty, before))

    @staticmethod
    def _added_text(w: _Work, code: str, name: str, qty: int, before: int) -> str:
        now = w.cart.qty_of(code)
        if now - before < qty:
            return t("added_capped", qty=now, item=name, max=MAX_QTY)
        return t("added", qty=qty, item=name)

    async def _back(self, w: _Work) -> list[OutgoingMessage]:
        s = w.state
        if s is ConvState.BROWSE_ITEMS:
            return self._show_categories(w)
        if s is ConvState.EDIT_CART:
            return self._to_cart(w)
        if s is ConvState.CHOOSE_QTY:
            mode = w.ctx.pop("qty_mode", "add")
            w.ctx.pop("qty_item", None)
            if mode == "set":
                return self._edit_cart(w)
            category = w.ctx.get("category")
            if category:
                return self._open_category(w, category)
            return self._show_categories(w)
        return [await self._prompt(w)]

    def _to_cart(self, w: _Work, prefix: str | None = None) -> list[OutgoingMessage]:
        removed = w.cart.drop_unavailable(self.menu) + self._drop_liquor(w)
        if removed:
            prefix = _join(prefix, t("items_removed", items=self._names(removed)))
        if w.cart.is_empty():
            w.state = ConvState.IDLE
            return [self._greeting_msg(w, _join(prefix, text.cart_empty()))]
        w.state = ConvState.CART_REVIEW
        priced = w.cart.price(self.menu, self.settings)
        summary = text.cart_summary(priced, free_above=self.settings.free_delivery_above_npr)
        return [OutgoingMessage(
            text=text.clip(_join(prefix, summary), MAX_TEXT),
            options=[_opt("CART:checkout", t("opt_checkout")),
                     _opt("CART:add_more", t("opt_add_more")),
                     _opt("CART:edit", t("opt_edit_cart")),
                     _opt("CART:clear", t("opt_clear_cart"))],
            list_button=t("cart_list_button"),
        )]

    def _edit_cart(self, w: _Work, prefix: str | None = None) -> list[OutgoingMessage]:
        w.cart.drop_unavailable(self.menu)
        if w.cart.is_empty():
            return self._to_cart(w, prefix)
        w.state = ConvState.EDIT_CART
        priced = w.cart.price(self.menu, self.settings)
        options = [_opt(f"LINE:{p.item.code}", p.item.name,
                        t("edit_row", qty=p.qty, amount=text.money(p.line_total)))
                   for p in priced.lines[:MAX_OPTIONS - 1]]
        options.append(_opt("NAV:back", t("opt_back"), t("back_to_cart")))
        body = t("edit_cart_text")
        if len(priced.lines) > MAX_OPTIONS - 1:
            body += " " + t("edit_cart_more", shown=MAX_OPTIONS - 1, count=len(priced.lines))
        return [OutgoingMessage(text=_join(prefix, body), options=options, style="list",
                                list_button=t("items_list_button"),
                                header=t("edit_cart_header"))]

    def _edit_line(self, w: _Work, code: str) -> list[OutgoingMessage]:
        item = self.menu.get_item(code)
        if item is None or w.cart.qty_of(code) == 0:
            return self._edit_cart(w, t("not_in_cart"))
        w.state = ConvState.CHOOSE_QTY
        w.ctx.update(qty_item=code, qty_mode="set")
        return [self._qty_msg(w, item)]

    def _clear_cart(self, w: _Work) -> list[OutgoingMessage]:
        w.cart.clear()
        w.clear_flow()
        w.state = ConvState.IDLE
        return [self._greeting_msg(w, t("cart_cleared"))]

    def _checkout_blocker(self, w: _Work) -> list[OutgoingMessage] | None:
        """Shared checks for checkout and Confirm: availability, hours, minimum."""
        removed = w.cart.drop_unavailable(self.menu)
        if removed:
            return self._to_cart(w, t("items_removed", items=self._names(removed)))
        liquor = self._liquor(w)
        if any(ln for ln in w.cart.lines if self._is_liquor(ln.code)):
            if not liquor.sellable:
                dropped = self._drop_liquor(w, force=True)
                return self._to_cart(w, _join(liquor.note,
                                              t("items_removed", items=self._names(dropped))))
            if not w.ctx.get("age_ok"):
                return self._age_gate(w, "CART:checkout")
        if w.cart.is_empty():
            return self._to_cart(w)
        if not is_open(w.now, self.settings):
            w.state = ConvState.CART_REVIEW
            return [OutgoingMessage(text=text.closed_now(self.settings), style="buttons",
                                    options=[_opt("MENU", t("opt_menu")),
                                             _opt("CART:view", t("opt_cart"))])]
        priced = w.cart.price(self.menu, self.settings)
        if priced.subtotal < self.settings.min_order_npr:
            w.state = ConvState.CART_REVIEW
            return [OutgoingMessage(
                text=text.below_minimum(self.settings.min_order_npr, priced.subtotal),
                options=[_opt("CART:add_more", t("opt_add_more")),
                         _opt("CART:view", t("opt_view_cart"))],
                style="buttons")]
        return None

    async def _checkout(self, w: _Work) -> list[OutgoingMessage]:
        blocked = self._checkout_blocker(w)
        if blocked is not None:
            return blocked
        prefix = await self._replace_pending_order(w)
        w.clear_flow()
        if w.saved_name and w.saved_phone and w.saved_address:
            w.state = ConvState.CONFIRM_DETAILS
            return [self._confirm_details_msg(w, prefix)]
        return self._ask_name(w, prefix)

    async def _replace_pending_order(self, w: _Work) -> str | None:
        """A new checkout replaces an older unpaid order instead of leaving it dangling."""
        pending = self._pending_order(w)
        w.ctx.pop("pending_order_id", None)
        if pending is None or not is_unpaid_awaiting(pending) or pending.payment_claimed:
            return None
        await self.orders.cancel(pending.id, reason="replaced by new checkout", notify=False)
        return t("replaced_order", ref=pending.order_ref)

    async def _use_saved(self, w: _Work) -> list[OutgoingMessage]:
        if w.state is not ConvState.CONFIRM_DETAILS or not (
                w.saved_name and w.saved_phone and w.saved_address):
            return [await self._prompt(w, text.not_understood())]
        w.ctx.update(draft_name=w.saved_name, draft_phone=w.saved_phone,
                     draft_address=w.saved_address)
        return self._choose_payment(w)

    def _new_address(self, w: _Work) -> list[OutgoingMessage]:
        """Returning customer, same name and phone, new place."""
        if w.state is not ConvState.CONFIRM_DETAILS or not (w.saved_name and w.saved_phone):
            return self._ask_name(w)
        w.ctx.update(draft_name=w.saved_name, draft_phone=w.saved_phone)
        return self._ask_address(w)

    def _ask_name(self, w: _Work, prefix: str | None = None) -> list[OutgoingMessage]:
        w.state = ConvState.ASK_NAME
        return [OutgoingMessage(text=_join(prefix, text.ask_name()))]

    def _wa_phone(self, w: _Work) -> str | None:
        if w.msg.channel is Channel.WHATSAPP:
            return phone_from_wa_id(w.msg.user_id)
        return None

    def _ask_phone(self, w: _Work, prefix: str | None = None) -> list[OutgoingMessage]:
        w.state = ConvState.ASK_PHONE
        wa = self._wa_phone(w)
        body = text.ask_phone(w.ctx.get("draft_name"), mask_phone(wa) if wa else None)
        options = [_opt("PHONE:use_wa", t("opt_use_number"))] if wa else []
        return [OutgoingMessage(text=_join(prefix, body), options=options, style="buttons")]

    async def _use_wa_phone(self, w: _Work) -> list[OutgoingMessage]:
        wa = self._wa_phone(w)
        if w.state is not ConvState.ASK_PHONE or wa is None:
            return [await self._prompt(w, text.not_understood())]
        w.ctx["draft_phone"] = wa
        return self._ask_address(w)

    def _ask_address(self, w: _Work) -> list[OutgoingMessage]:
        w.state = ConvState.ASK_ADDRESS
        return [OutgoingMessage(text=text.ask_address())]

    def _methods(self) -> list[PaymentMethod]:
        return list(self.payments.available_methods())

    def _choose_payment(self, w: _Work, prefix: str | None = None) -> list[OutgoingMessage]:
        w.state = ConvState.CHOOSE_PAYMENT
        pending = self._pending_order(w)
        if pending is not None and is_unpaid_awaiting(pending):
            total = pending.total
        else:
            total = w.cart.price(self.menu, self.settings).total
        return [OutgoingMessage(text=_join(prefix, text.choose_payment(total)),
                                options=text.payment_options(self._methods()))]

    def _details_complete(self, w: _Work) -> bool:
        return all(w.ctx.get(k) for k in ("draft_name", "draft_phone", "draft_address"))

    async def _pay(self, w: _Work, arg: str) -> list[OutgoingMessage]:
        payable_states = (ConvState.CHOOSE_PAYMENT, ConvState.AWAITING_PAYMENT,
                          ConvState.CONFIRM_ORDER)
        if arg == "change":
            if w.state in payable_states:
                return self._choose_payment(w)
            return [await self._prompt(w, text.not_understood())]
        try:
            method = PaymentMethod(arg)
        except ValueError:
            return [await self._prompt(w, text.not_understood())]
        if w.state not in payable_states:
            return [await self._prompt(w, text.not_understood())]
        if method not in self._methods():
            return self._choose_payment(w, t("pay_method_unavailable"))

        pending = self._pending_order(w)
        if pending is not None and is_unpaid_awaiting(pending):
            # payment retry: never a second order
            view = self.orders.change_method(pending.id, method)
            return await self._start_payment(w, view)
        w.ctx.pop("pending_order_id", None)
        if w.state is ConvState.AWAITING_PAYMENT:
            w.state = ConvState.IDLE
            return [self._greeting_msg(w)]
        if w.cart.is_empty():
            return self._to_cart(w)
        if not self._details_complete(w):
            return self._ask_name(w)
        w.ctx["method"] = method.value
        w.state = ConvState.CONFIRM_ORDER
        return [self._confirm_order_msg(w)]

    async def _start_payment(self, w: _Work, order: OrderView) -> list[OutgoingMessage]:
        w.ctx["pending_order_id"] = order.id
        try:
            start = await self.payments.start(order)
        except Exception:
            log.exception("payment start failed for %s (%s)", order.order_ref,
                          order.payment_method)
            return self._choose_payment(w, t("pay_method_failed"))
        if start.confirmed_now:
            w.state = ConvState.ORDER_PLACED
            w.ctx.pop("pending_order_id", None)
        else:
            w.state = ConvState.AWAITING_PAYMENT
        return list(start.messages[:MAX_MESSAGES])

    async def _confirm_yes(self, w: _Work) -> list[OutgoingMessage]:
        if w.state is not ConvState.CONFIRM_ORDER:
            latest = self.orders.latest_for_user(w.msg.channel, w.msg.user_id)
            if latest is not None and latest.status is not OrderStatus.CANCELLED \
                    and w.cart.is_empty():
                return [OutgoingMessage(
                    text=_join(t("already_placed", ref=latest.order_ref),
                               text.status_update(latest)),
                    options=self._after_order_options())]
            return [await self._prompt(w, text.not_understood())]
        blocked = self._checkout_blocker(w)
        if blocked is not None:
            return blocked
        try:
            method = PaymentMethod(w.ctx.get("method", ""))
        except ValueError:
            return self._choose_payment(w)
        if method not in self._methods():
            return self._choose_payment(w, t("pay_method_unavailable"))
        if not self._details_complete(w):
            return self._ask_name(w)
        order = self.orders.create_order(
            channel=w.msg.channel, user_id=w.msg.user_id, cart=w.cart,
            name=w.ctx["draft_name"], phone=w.ctx["draft_phone"],
            address=w.ctx["draft_address"], note=w.ctx.get("note"), method=method,
            source_message_id=w.msg.message_id,
        )
        w.cart.clear()
        w.clear_flow()
        w.saved_name, w.saved_phone = order.customer_name, order.phone
        w.saved_address = order.address
        return await self._start_payment(w, order)

    def _pending_order(self, w: _Work) -> OrderView | None:
        order_id = w.ctx.get("pending_order_id")
        if not isinstance(order_id, int):
            return None
        return self.orders.get(order_id)

    async def _claim_paid(self, w: _Work) -> list[OutgoingMessage]:
        order = self._pending_order(w)
        if order is None or not is_unpaid_awaiting(order):
            return self._status(w)
        if order.payment_method is not PaymentMethod.FONEPAY:
            return [await self._awaiting_msg(w, t("online_auto_confirm"))]
        self.orders.set_payment_claimed(order.id)
        w.state = ConvState.AWAITING_PAYMENT
        return [OutgoingMessage(text=text.payment_claimed(order))]

    async def _on_media(self, w: _Work) -> list[OutgoingMessage]:
        if w.state is ConvState.AWAITING_PAYMENT:
            return await self._claim_paid(w)
        return [await self._prompt(w, t("media_received"))]

    def _after_order_options(self) -> list[Option]:
        return [_opt("MENU", t("opt_menu")), _opt("HANDOFF", t("opt_staff"))]

    def _status(self, w: _Work) -> list[OutgoingMessage]:
        latest = self.orders.latest_for_user(w.msg.channel, w.msg.user_id)
        if latest is None:
            return [OutgoingMessage(text=t("no_orders"), options=[_opt("MENU", t("opt_menu"))])]
        return [OutgoingMessage(text=text.status_update(latest),
                                options=self._after_order_options(), style="buttons")]

    def _handoff(self, w: _Work) -> list[OutgoingMessage]:
        """Pause the bot for this chat and flag it on the kitchen board."""
        minutes = self.settings.handoff_minutes
        until = w.now + timedelta(minutes=minutes)
        w.ctx["handoff_until"] = until.isoformat()
        w.ctx["handoff_since"] = w.now.isoformat()
        log.info("handoff: %s customer asked for staff (bot paused %d min)",
                 w.msg.channel, minutes)
        closed = None if is_open(w.now, self.settings) else opening_text(self.settings)
        return [OutgoingMessage(text=text.handoff(self.settings.kitchen_phone or None,
                                                  minutes=minutes, closed_hours=closed))]

    async def _cancel(self, w: _Work) -> list[OutgoingMessage]:
        phone = self.settings.kitchen_phone or None
        menu_opt = [_opt("MENU", t("opt_menu"))]
        pending = self._pending_order(w)
        if pending is not None:
            if is_unpaid_awaiting(pending) and pending.payment_claimed:
                # the customer says they paid: only staff may cancel (refund) it
                return [OutgoingMessage(text=text.handoff_cancel_claimed(pending, phone))]
            if is_unpaid_awaiting(pending):
                await self.orders.cancel(pending.id, reason="customer", notify=False)
                self._reset(w)
                return [OutgoingMessage(text=text.order_cancelled(pending), options=menu_opt)]
            if pending.status in ACTIVE_CONFIRMED:
                self._reset(w)
                return [OutgoingMessage(text=text.handoff_cancel(pending, phone))]
        elif w.cart.is_empty():
            latest = self.orders.latest_for_user(w.msg.channel, w.msg.user_id)
            if latest is not None and latest.status in ACTIVE_CONFIRMED:
                self._reset(w)
                return [OutgoingMessage(text=text.handoff_cancel(latest, phone))]
        had_cart = not w.cart.is_empty()
        self._reset(w)
        body = t("cart_cleared_cancel") if had_cart else t("cancelled")
        return [OutgoingMessage(text=body, options=menu_opt)]

    def _reset(self, w: _Work) -> None:
        w.cart.clear()
        keep = {k: w.ctx[k] for k in ("handoff_until", "handoff_since") if k in w.ctx}
        w.ctx.clear()
        w.ctx.update(keep)
        w.state = ConvState.IDLE

    async def _add_items(self, w: _Work, result: NLUResult) -> list[OutgoingMessage] | None:
        if w.state is ConvState.AWAITING_PAYMENT:
            order = self._pending_order(w)
            if order is not None and is_unpaid_awaiting(order):
                return [await self._awaiting_msg(w, t("finish_payment_first"))]
        added: list[str] = []
        note: str | None = None
        liquor_ok = self._liquor(w).sellable
        for nlu_item in result.items:
            item = self.menu.get_item(nlu_item.code)
            if item is None or not item.available or (item.is_liquor and not liquor_ok):
                continue
            qty = max(1, min(int(nlu_item.qty), MAX_QTY))
            before = w.cart.qty_of(item.code)
            try:
                w.cart.add(item.code, qty)
            except CartFullError:
                note = t("cart_full", max=MAX_LINES)
                break
            now = w.cart.qty_of(item.code)
            added.append(text.line_short(qty, item.name) if now - before == qty
                         else t("line_capped", qty=now, item=item.name, max=MAX_QTY))
        if not added:
            return None
        w.clear_flow()
        return self._to_cart(w, _join(t("added_many", items=", ".join(added)), note))

    # ================================================================== liquor

    def _liquor(self, w: _Work) -> LiquorState:
        return liquor_state(w.now, self.settings)

    def _is_liquor(self, code: str) -> bool:
        item = self.menu.get_item(code)
        return item is not None and item.is_liquor

    def _categories(self, w: _Work) -> list:
        """Menu categories the chat offers: liquor only while it may be sold."""
        sellable = self._liquor(w).sellable
        return [c for c in self.menu.available_categories() if sellable or not c.is_liquor]

    def _drop_liquor(self, w: _Work, *, force: bool = False) -> list[str]:
        """Take bottles out of the cart when liquor cannot be sold now (or `force`)."""
        if not force and self._liquor(w).sellable:
            return []
        codes = [ln.code for ln in w.cart.lines if self._is_liquor(ln.code)]
        for code in codes:
            w.cart.remove(code)
        return codes

    def _liquor_gate(self, w: _Work, then: str) -> list[OutgoingMessage] | None:
        """None when bottles may be shown now; else the reason, or the 18+ question."""
        liquor = self._liquor(w)
        if not liquor.sellable:
            return self._show_categories(w, liquor.note)
        if not w.ctx.get("age_ok"):
            return self._age_gate(w, then)
        return None

    def _age_gate(self, w: _Work, then: str) -> list[OutgoingMessage]:
        w.ctx["age_next"] = then
        w.state = ConvState.BROWSE_CATEGORIES
        return [OutgoingMessage(text=t("age_question", age=self.settings.liquor_min_age),
                                options=[_opt("AGE:yes", t("opt_age_yes")),
                                         _opt("AGE:no", t("opt_age_no"))],
                                style="buttons")]

    async def _age_answer(self, w: _Work, yes: bool) -> list[OutgoingMessage]:
        then = str(w.ctx.pop("age_next", "") or "")
        if not yes:
            w.ctx.pop("age_ok", None)
            dropped = self._drop_liquor(w, force=True)
            prefix = t("age_declined")
            if dropped:
                prefix = _join(prefix, t("items_removed", items=self._names(dropped)))
            return self._show_categories(w, prefix)
        w.ctx["age_ok"] = True
        if then.startswith(("CAT:", "ITEM:", "CART:")):
            return await self._on_payload(w, then)
        return self._show_categories(w)

    def _names(self, codes: list[str]) -> str:
        names = []
        for code in codes:
            item = self.menu.get_item(code)
            names.append(item.name if item else code)
        return ", ".join(names)
