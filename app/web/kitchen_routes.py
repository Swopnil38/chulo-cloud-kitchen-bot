"""Kitchen screen (LAN only): order board, status actions, payments, reprint, Excel export."""
from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote, urlsplit

import anyio
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import select

from app.container import Container
from app.contracts import Channel, OrderStatus, OrderView, PaymentMethod, PaymentStatus
from app.core import messages
from app.core.clock import local_day_bounds_utc, to_local, utcnow
from app.core.menu import Menu, MenuError
from app.core.orders import InvalidTransition, OrderNotFound
from app.db import repo
from app.db.models import Order
from app.kitchen.excel import ExcelLocked, ExcelLog
from app.kitchen.ticket import METHOD_LABEL
from app.payments import store
from app.web.deps import get_container

ContainerDep = Annotated[Container, Depends(get_container)]


log = logging.getLogger(__name__)

_basic = HTTPBasic(auto_error=False, realm="Kitchen")

# board pages: never cached, never framed (a framed board would post with its own Origin)
PAGE_HEADERS = {"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                "Content-Security-Policy": "frame-ancestors 'none'",
                "X-Content-Type-Options": "nosniff"}


# ------------------------------------------------------------------ security

def require_staff(request: Request,
                  credentials: Annotated[HTTPBasicCredentials | None, Depends(_basic)]) -> str:
    """HTTP Basic auth; never disabled (an empty password locks everyone out)."""
    s = get_container(request).settings
    challenge = {"WWW-Authenticate": 'Basic realm="Kitchen", charset="UTF-8"'}
    who = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "")
    if _too_many_failures(who):
        raise HTTPException(status_code=429, detail="Too many wrong passwords. Wait 10 minutes.")
    if credentials is None or not s.kitchen_password:
        raise HTTPException(status_code=401, detail="Login required", headers=challenge)
    user_ok = secrets.compare_digest(credentials.username.encode("utf-8"),
                                     s.kitchen_username.encode("utf-8"))
    pass_ok = secrets.compare_digest(credentials.password.encode("utf-8"),
                                     s.kitchen_password.encode("utf-8"))
    if not (user_ok and pass_ok):
        _failed(who)
        raise HTTPException(status_code=401, detail="Wrong username or password",
                            headers=challenge)
    return credentials.username


# wrong kitchen passwords per visitor: 10 in 10 minutes locks that visitor out for a while
_FAILS: dict[str, list[float]] = {}
_FAIL_LIMIT, _FAIL_WINDOW = 10, 600.0


def _recent_failures(who: str) -> list[float]:
    now = time.monotonic()
    fails = [t for t in _FAILS.get(who, []) if now - t < _FAIL_WINDOW]
    if fails:
        _FAILS[who] = fails
    else:
        _FAILS.pop(who, None)
    return fails


def _too_many_failures(who: str) -> bool:
    return len(_recent_failures(who)) >= _FAIL_LIMIT


def _failed(who: str) -> None:
    if len(_FAILS) > 5000:          # never grow without bound
        _FAILS.clear()
    _FAILS.setdefault(who, []).append(time.monotonic())


def require_same_origin(request: Request) -> None:
    """CSRF guard for POSTs: Origin (else Referer) must match the Host header."""
    value = request.headers.get("origin") or request.headers.get("referer")
    host = request.headers.get("host", "")
    if not value or value == "null" or not host or urlsplit(value).netloc != host:
        raise HTTPException(status_code=403, detail="Cross-site request blocked")


router = APIRouter(prefix="/kitchen", dependencies=[Depends(require_staff)])


# ------------------------------------------------------------------ board model

COLUMNS: list[tuple[OrderStatus, str]] = [
    (OrderStatus.AWAITING_PAYMENT, "Awaiting payment"),
    (OrderStatus.CONFIRMED, "New"),
    (OrderStatus.PREPARING, "Preparing"),
    (OrderStatus.READY, "Ready"),
    (OrderStatus.OUT_FOR_DELIVERY, "Out for delivery"),
]
STATUS_LABEL = {
    OrderStatus.AWAITING_PAYMENT: "Awaiting payment",
    OrderStatus.CONFIRMED: "New",
    OrderStatus.PREPARING: "Preparing",
    OrderStatus.READY: "Ready",
    OrderStatus.OUT_FOR_DELIVERY: "Out for delivery",
    OrderStatus.DELIVERED: "Delivered",
    OrderStatus.CANCELLED: "Cancelled",
}
NEXT_ACTIONS: dict[OrderStatus, list[tuple[OrderStatus, str]]] = {
    OrderStatus.CONFIRMED: [(OrderStatus.PREPARING, "Start preparing")],
    OrderStatus.PREPARING: [(OrderStatus.READY, "Mark ready")],
    OrderStatus.READY: [(OrderStatus.OUT_FOR_DELIVERY, "Send out"),
                        (OrderStatus.DELIVERED, "Picked up")],
    OrderStatus.OUT_FOR_DELIVERY: [(OrderStatus.DELIVERED, "Delivered")],
}
CANCELLABLE = {OrderStatus.AWAITING_PAYMENT, OrderStatus.CONFIRMED, OrderStatus.PREPARING,
               OrderStatus.READY}
CHANNEL_NAMES = {"whatsapp": "WhatsApp", "messenger": "Messenger", "instagram": "Instagram",
                 "web": "Web", "cli": "Test chat"}
LATE_MINUTES = 30
_MONTH_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


@dataclass(frozen=True, slots=True)
class Badge:
    text: str
    tone: str   # paid | due | claimed | unpaid | failed


def payment_badge(o: OrderView) -> Badge:
    if o.payment_status is PaymentStatus.PAID:
        return Badge(f"PAID {METHOD_LABEL[o.payment_method]}", "paid")
    if o.payment_status is PaymentStatus.COD_DUE:
        return Badge(f"COD Rs {o.total:,}", "due")
    if o.payment_method is PaymentMethod.FONEPAY and o.payment_claimed:
        return Badge("FONEPAY CLAIMED - verify", "claimed")
    if o.payment_status is PaymentStatus.FAILED:
        return Badge(f"FAILED {METHOD_LABEL[o.payment_method]}", "failed")
    if o.payment_status is PaymentStatus.PENDING:
        return Badge(f"PENDING {METHOD_LABEL[o.payment_method]}", "unpaid")
    if o.payment_status is PaymentStatus.REFUNDED:
        return Badge("REFUNDED", "failed")
    return Badge(f"UNPAID {METHOD_LABEL[o.payment_method]}", "unpaid")


@dataclass(frozen=True, slots=True)
class Card:
    order: OrderView
    age_minutes: int
    late: bool
    time_text: str
    badge: Badge
    actions: list[tuple[str, str]]          # (status value, label)
    can_cancel: bool
    can_confirm_payment: bool
    status_label: str
    deliver_text: str = ""                  # "18:30" for a scheduled web order, "" = ASAP


def _card(o: OrderView, now: datetime, tz: str) -> Card:
    start = o.confirmed_at or o.created_at
    age = max(0, int((now - start).total_seconds() // 60))
    active = o.status not in (OrderStatus.DELIVERED, OrderStatus.CANCELLED)
    return Card(
        order=o, age_minutes=age, late=active and age >= LATE_MINUTES,
        time_text=to_local(start, tz).strftime("%H:%M"), badge=payment_badge(o),
        actions=[(s.value, label) for s, label in NEXT_ACTIONS.get(o.status, [])],
        can_cancel=o.status in CANCELLABLE,
        can_confirm_payment=(o.status is OrderStatus.AWAITING_PAYMENT
                             and o.payment_method is PaymentMethod.FONEPAY
                             and o.payment_status is not PaymentStatus.PAID),
        status_label=STATUS_LABEL[o.status],
        deliver_text=to_local(o.deliver_at, tz).strftime("%H:%M") if o.deliver_at else "",
    )


# ------------------------------------------------------------------ cached header probes

_cache: dict[str, tuple[float, str]] = {}


async def _cached(key: str, ttl: float, fn: Any) -> str:
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    try:
        value = await fn()
    except Exception as exc:  # a probe must never break the board
        value = f"error: {exc.__class__.__name__}"
    _cache[key] = (time.monotonic(), value)
    return value


async def printer_status(c: Container) -> str:
    printer = getattr(c.sink, "printer", None)
    if printer is None:
        return "not connected (no printer configured)"

    async def probe() -> str:
        return await anyio.to_thread.run_sync(printer.check)

    return await _cached(f"printer:{id(printer)}", 30, probe)


async def llm_status(c: Container) -> str:
    if c.settings.llm_provider == "none":
        return "off (keyword matching)"
    llm = getattr(c.nlu, "llm", None)
    health = getattr(llm, "health", None)
    if health is None:
        return f"{c.settings.llm_provider} (status unknown)"

    async def probe() -> str:
        ok = await asyncio.wait_for(health(), timeout=3)
        return "ok" if ok else "not reachable (keyword fallback)"

    return await _cached(f"llm:{id(llm)}", 60, probe)


@dataclass(frozen=True, slots=True)
class Link:
    """WhatsApp link indicator on the board header."""
    state: str   # ok | warn | bad | off
    text: str


async def whatsapp_link(c: Container) -> Link:
    """Is WhatsApp reachable? For the web bridge, ask its local /health (cached 15 s)."""
    s = c.settings
    if not s.whatsapp_enabled:
        return Link("off", "off")
    if not s.whatsapp_web_bridge:
        return Link("ok", "Cloud API")
    base = s.bridge_url.rstrip("/")

    async def probe() -> str:
        resp = await c.http.get(f"{base}/health", timeout=2)
        data = resp.json() if resp.status_code == 200 else {}
        return "connected" if data.get("connected") else "not linked"

    value = await _cached(f"bridge:{base}", 15, probe)
    if value == "connected":
        return Link("ok", "connected")
    if value == "not linked":
        return Link("warn", "not linked - scan the QR")
    return Link("bad", "bridge not running")


def _redirect(msg: str | None = None, err: str | None = None, to: str = "/kitchen") -> Response:
    params = []
    if msg:
        params.append("msg=" + quote(msg[:200]))
    if err:
        params.append("err=" + quote(err[:200]))
    url = to + ("?" + "&".join(params) if params else "")
    return RedirectResponse(url, status_code=303)


def _require_order(c: Container, order_id: int) -> OrderView:
    view = c.orders.get(order_id)
    if view is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return view


# ------------------------------------------------------------------ pages

@router.get("")
async def board(c: ContainerDep, request: Request,
                msg: str | None = None, err: str | None = None) -> Response:
    s = c.settings
    now = utcnow()
    today = to_local(now, s.timezone).date()
    cards = [_card(o, now, s.timezone) for o in c.orders.list_board(today)]
    columns = [(status.value, label, [cd for cd in cards if cd.order.status is status])
               for status, label in COLUMNS]
    done = [cd for cd in cards if cd.order.status in (OrderStatus.DELIVERED,
                                                      OrderStatus.CANCELLED)]
    done.sort(key=lambda cd: cd.order.id, reverse=True)
    alerts = [cd for cd in cards if cd.order.payment_alert or cd.order.print_error
              or cd.badge.tone == "claimed"]
    count, revenue = c.orders.today_stats()
    handoffs = _handoff_rows(c, now)
    budget = [b for b in c.budget.status() if b.channel is Channel.WHATSAPP]
    return c.templates.TemplateResponse(request, "kitchen.html", {
        "kitchen_name": s.kitchen_name,
        "channel_names": CHANNEL_NAMES,
        "refresh": max(5, s.kitchen_refresh_seconds),
        "columns": columns,
        "done": done,
        "alerts": alerts,
        "handoffs": handoffs,
        "count": count,
        "revenue": revenue,
        "printer": await printer_status(c),
        "printer_backend": s.printer_backend,
        "llm": await llm_status(c),
        "budget": budget[0] if budget else None,
        "whatsapp_enabled": s.whatsapp_enabled,
        "whatsapp_link": await whatsapp_link(c),
        "whatsapp_metered": s.whatsapp_metered,
        "menu_version": c.menu.version,
        "month": f"{today:%Y-%m}",
        "clock": to_local(now, s.timezone).strftime("%H:%M"),
        "msg": (msg or "")[:200],
        "err": (err or "")[:200],
    }, headers=PAGE_HEADERS)


@dataclass(frozen=True)
class HandoffRow:
    session_id: int
    label: str
    since: str
    link: str | None


def _handoff_rows(c: Container, now: datetime) -> list[HandoffRow]:
    """Customers who typed *staff*: the bot is quiet in their chat until staff turn it on."""
    tz = c.settings.timezone
    with c.session_factory() as db:
        handoffs = repo.active_handoffs(db, now)
    rows = []
    for h in handoffs:
        phone = h.phone or (h.user_id if h.user_id.isdigit() else None)
        link = (f"https://wa.me/{h.user_id}" if h.channel is Channel.WHATSAPP
                and h.user_id.isdigit() else None)
        label = f"{h.name} ({phone})" if phone else h.name
        since = to_local(h.since, tz).strftime("%H:%M") if h.since else ""
        rows.append(HandoffRow(h.session_id, f"{CHANNEL_NAMES.get(h.channel, h.channel)}: "
                               f"{label}", since, link))
    return rows


@router.get("/orders/{order_id}")
async def order_detail(c: ContainerDep, request: Request, order_id: int) -> Response:
    o = _require_order(c, order_id)
    s = c.settings
    payments = [{
        "provider": p.provider, "ref": p.provider_ref, "txn": p.provider_txn_id or "",
        "amount": p.amount, "status": p.status,
        "created": to_local(p.created_at, s.timezone).strftime("%Y-%m-%d %H:%M"),
        "verified": (to_local(p.verified_at, s.timezone).strftime("%H:%M")
                     if p.verified_at else ""),
    } for p in store.for_order(c.session_factory, order_id)]
    return c.templates.TemplateResponse(request, "kitchen_order.html", {
        "kitchen_name": s.kitchen_name,
        "card": _card(o, utcnow(), s.timezone),
        "channel_names": CHANNEL_NAMES,
        "payments": payments,
        "created": to_local(o.created_at, s.timezone).strftime("%Y-%m-%d %H:%M"),
    }, headers=PAGE_HEADERS)


# ------------------------------------------------------------------ actions

csrf = [Depends(require_same_origin)]


@router.post("/orders/{order_id}/status", dependencies=csrf)
async def change_status(order_id: int, status: Annotated[str, Form()],
                        c: ContainerDep) -> Response:
    o = _require_order(c, order_id)
    try:
        target = OrderStatus(status)
        view = await c.orders.set_status(order_id, target)
    except (ValueError, InvalidTransition) as exc:
        return _redirect(err=f"{o.order_ref}: {exc}")
    return _redirect(msg=f"{view.order_ref} is now {STATUS_LABEL[view.status].lower()}")


@router.post("/orders/{order_id}/cancel", dependencies=csrf)
async def cancel_order(c: ContainerDep, order_id: int) -> Response:
    o = _require_order(c, order_id)
    try:
        await c.orders.cancel(order_id, reason="kitchen")
    except InvalidTransition as exc:
        return _redirect(err=f"{o.order_ref}: {exc}")
    msg = f"{o.order_ref} cancelled"
    if o.payment_status is PaymentStatus.PAID:
        msg += " - it was paid online: refund it in the provider app"
    return _redirect(msg=msg)


def _awaiting_fonepay(o: OrderView, *, allow_failed: bool = False) -> bool:
    """Fonepay buttons act only on orders still waiting for a Fonepay payment (the card on a
    board that has not refreshed yet may be stale: the customer can switch method).
    Confirm also works after a reject, so a wrong "not found" can be undone."""
    ok = (PaymentStatus.UNPAID, PaymentStatus.PENDING) + ((PaymentStatus.FAILED,)
                                                          if allow_failed else ())
    return (o.status is OrderStatus.AWAITING_PAYMENT
            and o.payment_method is PaymentMethod.FONEPAY and o.payment_status in ok)


@router.post("/orders/{order_id}/confirm-payment", dependencies=csrf)
async def confirm_payment(c: ContainerDep, order_id: int) -> Response:
    o = _require_order(c, order_id)
    if not _awaiting_fonepay(o, allow_failed=True):
        return _redirect(err=f"{o.order_ref}: not waiting for a Fonepay payment any more")
    staff_confirm = getattr(c.payments, "staff_confirm", None)
    try:
        if staff_confirm is not None:
            view = await staff_confirm(order_id)
        else:
            view = await c.orders.mark_paid(order_id, method=PaymentMethod.FONEPAY,
                                            payment_ref="staff")
    except (InvalidTransition, OrderNotFound) as exc:
        return _redirect(err=f"{o.order_ref}: {exc}")
    if view.payment_alert:
        return _redirect(err=f"{view.order_ref}: {view.payment_alert}")
    return _redirect(msg=f"{view.order_ref} payment confirmed - ticket sent to the kitchen")


@router.post("/orders/{order_id}/reject-payment", dependencies=csrf)
async def reject_payment(c: ContainerDep, order_id: int) -> Response:
    o = _require_order(c, order_id)
    if not _awaiting_fonepay(o):
        return _redirect(err=f"{o.order_ref}: not waiting for a Fonepay payment any more")
    staff_reject = getattr(c.payments, "staff_reject", None)
    if staff_reject is not None:
        view = await staff_reject(order_id)
    else:
        view = await c.orders.mark_payment_failed(order_id, reason="Payment not found")
    if view.payment_status is not PaymentStatus.FAILED:
        return _redirect(err=f"{o.order_ref}: payment can no longer be rejected")
    return _redirect(msg=f"{view.order_ref}: customer asked to choose another payment method")


@router.post("/orders/{order_id}/clear-alert", dependencies=csrf)
async def clear_alert(c: ContainerDep, order_id: int) -> Response:
    o = _require_order(c, order_id)
    c.orders.clear_payment_alert(order_id)
    return _redirect(msg=f"{o.order_ref}: alert cleared")


@router.post("/orders/{order_id}/reprint", dependencies=csrf)
async def reprint(c: ContainerDep, order_id: int) -> Response:
    o = _require_order(c, order_id)
    if c.settings.printer_backend == "none":
        return _redirect(err="Printing is turned off (PRINTER_BACKEND=none)")
    result = await c.orders.reprint(order_id)
    if result.printed:
        return _redirect(msg=f"{o.order_ref}: ticket printed")
    return _redirect(err=f"{o.order_ref}: print failed - {result.print_error or 'unknown'}")


@router.post("/handoffs/{session_id}/resume", dependencies=csrf)
async def resume_bot(c: ContainerDep, session_id: int) -> Response:
    """Staff finished talking to the customer: the bot answers that chat again."""
    with c.session_factory() as db, db.begin():
        ended = repo.end_handoff(db, session_id)
    if not ended:
        return _redirect(err="That chat is not waiting for staff any more.")
    return _redirect(msg="Bot is answering that customer again.")


@router.post("/menu/reload", dependencies=csrf)
async def reload_menu(c: ContainerDep) -> Response:
    try:
        menu = Menu.load(c.settings.menu_file)
    except (MenuError, OSError) as exc:
        return _redirect(err=f"Menu not loaded, old menu kept: {exc}")
    try:
        wording = messages.Messages.load(c.settings.messages_file)
    except messages.MessagesError as exc:
        return _redirect(err=f"Messages not loaded, old wording kept: {str(exc)[:150]}")
    c.reload_menu(menu)
    messages.install(wording)
    return _redirect(msg=f"Menu and messages reloaded (version {menu.version})")


def _month_orders(c: Container, year: int, month: int) -> list[OrderView]:
    tz = c.settings.timezone
    start, _ = local_day_bounds_utc(date(year, month, 1), tz)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    end, _ = local_day_bounds_utc(nxt, tz)
    with c.session_factory() as db:
        rows = db.scalars(select(Order).where(Order.confirmed_at.is_not(None),
                                              Order.confirmed_at >= start,
                                              Order.confirmed_at < end)
                          .order_by(Order.confirmed_at, Order.id)).all()
        return [o.to_view() for o in rows]


@router.get("/export")
async def export_excel(c: ContainerDep, month: str | None = None) -> Response:
    s = c.settings
    month = month or f"{to_local(utcnow(), s.timezone):%Y-%m}"
    m = _MONTH_RE.match(month)
    if not m:
        return _redirect(err="Month must look like 2026-12")
    year, mon = int(m.group(1)), int(m.group(2))
    orders = _month_orders(c, year, mon)
    excel = ExcelLog(Path(s.excel_dir), s.timezone)
    try:
        path = await anyio.to_thread.run_sync(excel.export_month, year, mon, orders)
    except ExcelLocked as exc:
        return _redirect(err=str(exc))
    return FileResponse(path, filename=path.name, headers={"Cache-Control": "no-store"},
                        media_type="application/vnd.openxmlformats-officedocument."
                                   "spreadsheetml.sheet")


# ------------------------------------------------------------------ WhatsApp link (web bridge)

@dataclass(frozen=True, slots=True)
class BridgeView:
    state: str            # connected | qr | starting | down
    me: str = ""
    qr: str = ""          # data: URL of the QR image while not linked


async def _bridge_view(c: Container) -> BridgeView:
    s = c.settings
    try:
        resp = await c.http.get(f"{s.bridge_url.rstrip('/')}/status", timeout=3,
                                headers={"X-Bridge-Token": s.bridge_token})
    except Exception:  # bridge stopped or unreachable
        return BridgeView("down")
    if resp.status_code != 200:
        return BridgeView("down")
    data = resp.json()
    if data.get("connected"):
        return BridgeView("connected", me=str(data.get("me") or ""))
    qr = str(data.get("qr") or "")
    if qr.startswith("data:image/png;base64,"):
        return BridgeView("qr", qr=qr)
    return BridgeView("starting")


@router.get("/whatsapp")
async def whatsapp_page(request: Request, c: ContainerDep, msg: str | None = None,
                        err: str | None = None) -> Response:
    """Link or unlink the bot's WhatsApp number: status, QR to scan, disconnect button."""
    bridge = c.settings.whatsapp_web_bridge
    wa = await _bridge_view(c) if bridge else BridgeView("down")
    _cache.pop(f"bridge:{c.settings.bridge_url.rstrip('/')}", None)   # board pill follows
    return c.templates.TemplateResponse(request, "kitchen_whatsapp.html", {
        "kitchen_name": c.settings.kitchen_name, "bridge": bridge, "wa": wa,
        "refresh": 5 if bridge and wa.state in ("qr", "starting", "down") else None,
        "msg": msg, "err": err,
    }, headers=PAGE_HEADERS)


@router.post("/whatsapp/disconnect", dependencies=csrf)
async def whatsapp_disconnect(c: ContainerDep) -> Response:
    s = c.settings
    if not s.whatsapp_web_bridge:
        return _redirect(err="This kitchen does not use the QR link.", to="/kitchen/whatsapp")
    try:
        resp = await c.http.post(f"{s.bridge_url.rstrip('/')}/logout", timeout=15,
                                 headers={"X-Bridge-Token": s.bridge_token})
    except Exception:
        return _redirect(err="The WhatsApp bridge is not running.", to="/kitchen/whatsapp")
    if resp.status_code != 200:
        return _redirect(err=f"The bridge refused ({resp.status_code}). Check BRIDGE_TOKEN.",
                         to="/kitchen/whatsapp")
    log.warning("WhatsApp unlinked from the kitchen board")
    return _redirect(msg="WhatsApp disconnected. Scan the new QR to link a number again.",
                     to="/kitchen/whatsapp")

