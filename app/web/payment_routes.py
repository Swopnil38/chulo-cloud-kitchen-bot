"""Public payment routes (/pay/*): pay-link starts, provider returns and the Fonepay QR."""
from __future__ import annotations

import logging
import mimetypes
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, RedirectResponse, Response

from app.container import Container
from app.contracts import Channel, OrderStatus, OrderView, PaymentMethod, PaymentStatus
from app.core import text
from app.core.store import track_path
from app.payments import store
from app.payments.base import PaymentError, ProviderCheck, link_secret, verify_link_token
from app.payments.esewa import EsewaProvider
from app.payments.khalti import KhaltiProvider
from app.web.deps import get_container

if TYPE_CHECKING:
    from app.payments.service import PaymentServiceImpl

ContainerDep = Annotated[Container, Depends(get_container)]

if TYPE_CHECKING:
    from app.payments.service import PaymentServiceImpl

log = logging.getLogger(__name__)
router = APIRouter(prefix="/pay")

Tone = Literal["ok", "wait", "error"]

BACK_TO_CHAT = "You can close this page and return to the chat."

# Link-preview fetchers (Meta, WhatsApp and other apps fetch a URL to draw a preview). They must
# not open a payment attempt. In-app browsers (FBAN/FBAV, "Instagram 3xx") are real customers and
# do not match these tokens.
_PREVIEW_AGENTS = ("facebookexternalhit", "facebot", "meta-externalagent", "meta-externalfetcher",
                   "whatsapp/", "telegrambot", "twitterbot", "slackbot", "discordbot",
                   "linkedinbot", "skypeuripreview", "googlebot", "bingbot")


def is_link_preview(request: Request) -> bool:
    agent = request.headers.get("user-agent", "").lower()
    return any(token in agent for token in _PREVIEW_AGENTS)


def chat_links(c: Container) -> dict[str, str | None]:
    """Where the customer goes next: the WhatsApp chat (wa.me) and/or the kitchen phone."""
    digits = "".join(ch for ch in c.settings.whatsapp_chat_number if ch.isdigit())
    phone = c.settings.kitchen_phone.strip()
    return {"whatsapp_url": f"https://wa.me/{digits}" if len(digits) >= 8 else None,
            "kitchen_phone": phone or None}


def _page(request: Request, c: Container, *, title: str, message: str, tone: Tone,
          order: OrderView | None = None, status_code: int = 200) -> Response:
    web = order is not None and order.channel is Channel.WEB
    links = chat_links(c)
    if web:   # a web store order: back to its tracking page, not to a chat
        assert order is not None
        message = message.replace("in the chat", "on your order page").replace(
            "Go back to the chat", "Go back to your order page")
        links["whatsapp_url"] = None
    return c.templates.TemplateResponse(request, "pay_result.html", {
        "kitchen_name": c.settings.kitchen_name,
        "title": title,
        "message": message,
        "tone": tone,
        "order_ref": order.order_ref if order else None,
        "amount": text.money(order.total) if order else None,
        "footer": "You can close this page." if web else BACK_TO_CHAT,
        "track_url": track_path(c.settings, order.order_ref) if web and order else None,
        **links,
    }, status_code=status_code, headers={"Cache-Control": "no-store",
                                         "Referrer-Policy": "no-referrer"})


def _service(c: Container) -> PaymentServiceImpl | None:
    from app.payments.service import PaymentServiceImpl

    return c.payments if isinstance(c.payments, PaymentServiceImpl) else None


def _result_for(request: Request, c: Container, order: OrderView | None,
                payment_ref: str) -> Response:
    """Page that tells the customer where their payment stands after a verification."""
    if order is None:
        return _page(request, c, title="Order not found", tone="error",
                     message="We could not find this order.", status_code=404)
    if order.payment_status is PaymentStatus.PAID and order.paid_ref == payment_ref:
        return _page(request, c, title="Payment received", tone="ok", order=order,
                     message="Dhanyabad! Your order is confirmed and the kitchen has it. "
                             "We have also sent the confirmation in the chat.")
    if order.payment_status is PaymentStatus.PAID or order.status is OrderStatus.CANCELLED:
        return _page(request, c, title="Payment received", tone="wait", order=order,
                     message="We received this payment, but the order was already paid or "
                             "cancelled. Our staff will contact you about a refund.")
    if order.payment_status is PaymentStatus.FAILED:
        return _page(request, c, title="Payment not completed", tone="error", order=order,
                     message="The payment was not completed. Go back to the chat to try "
                             "again or pick another payment method.")
    return _page(request, c, title="Confirming your payment", tone="wait", order=order,
                 message="We are confirming your payment with the provider. You will get a "
                         "message in the chat as soon as it is confirmed.")


def _check_link(request: Request, c: Container, order_ref: str, token: str | None,
                method: PaymentMethod) -> OrderView | Response:
    """Shared checks for /pay/{method}/start links."""
    if not verify_link_token(link_secret(c.settings), order_ref, token):
        return _page(request, c, title="Link not valid", tone="error", status_code=403,
                     message="This payment link is not valid. Please use the latest link "
                             "from the chat.")
    order = c.orders.get_by_ref(order_ref)
    if order is None:
        return _page(request, c, title="Order not found", tone="error", status_code=404,
                     message="We could not find this order.")
    if order.payment_status is PaymentStatus.PAID:
        return _page(request, c, title="Already paid", tone="ok", order=order,
                     message="This order is already paid. Dhanyabad!")
    if order.status is not OrderStatus.AWAITING_PAYMENT:
        return _page(request, c, title="Order closed", tone="error", order=order,
                     message="This order is no longer waiting for payment. Type \"menu\" in "
                             "the chat to order again.")
    if order.payment_method is not method:
        return _page(request, c, title="Link replaced", tone="error", order=order,
                     message="You picked another payment method for this order. Please use "
                             "the latest link from the chat.")
    if method not in c.payments.available_methods():
        return _page(request, c, title="Not available", tone="error", order=order,
                     status_code=503,
                     message="This payment method is not available right now. Type \"change\" "
                             "in the chat to pick another one.")
    if is_link_preview(request):
        # no attempt, no provider call: only a neutral page for the preview card
        return _page(request, c, title=f"Pay with {text.method_title(method)}", tone="wait",
                     order=order, message="Open this link on your phone to pay.")
    return order


# ------------------------------------------------------------------ eSewa

@router.get("/esewa/start/{order_ref}")
async def esewa_start(c: ContainerDep, request: Request,
                      order_ref: str, t: str | None = None) -> Response:
    checked = _check_link(request, c, order_ref, t, PaymentMethod.ESEWA)
    if not isinstance(checked, OrderView):
        return checked
    order = checked
    svc = _service(c)
    provider = svc.provider(PaymentMethod.ESEWA) if svc else None
    if not isinstance(provider, EsewaProvider):
        return _page(request, c, title="Not available", tone="error", order=order,
                     status_code=503, message="eSewa is not available right now.")
    payment = provider.new_attempt(order)
    c.orders.set_payment_pending(order.id)
    fields = provider.client.build_form(order, payment.provider_ref)
    return c.templates.TemplateResponse(request, "esewa_redirect.html", {
        "kitchen_name": c.settings.kitchen_name,
        "action": c.settings.esewa_form_url_resolved(),
        "fields": fields,
        "order_ref": order.order_ref,
        "amount": text.money(order.total),
        **chat_links(c),
    }, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.get("/esewa/success")
async def esewa_success(c: ContainerDep, request: Request, data: str = "") -> Response:
    svc = _service(c)
    provider = svc.provider(PaymentMethod.ESEWA) if svc else None
    if svc is None or not isinstance(provider, EsewaProvider):
        return _page(request, c, title="Not available", tone="error", status_code=503,
                     message="eSewa is not available right now.")
    client = provider.client
    # (1) decode + verify the response signature
    try:
        payload = client.decode_response(data)
    except ValueError:
        return _page(request, c, title="Could not read payment", tone="error", status_code=400,
                     message="We could not read the reply from eSewa. If money was taken, "
                             "it will be confirmed automatically within a few minutes.")
    if not client.verify_response(payload):
        log.warning("eSewa success with a bad signature (uuid=%r)",
                    str(payload.get("transaction_uuid"))[:64])
        return _page(request, c, title="Could not verify payment", tone="error",
                     status_code=400,
                     message="We could not verify this payment reply. If money was taken, "
                             "it will be confirmed automatically within a few minutes.")
    # (2) our payments row
    uuid = str(payload.get("transaction_uuid", ""))
    payment = store.get_by_ref(c.session_factory, "esewa", uuid)
    if payment is None:
        return _page(request, c, title="Payment not found", tone="error", status_code=404,
                     message="We could not find this payment.")
    # (3) product code
    if str(payload.get("product_code")) != c.settings.esewa_product_code:
        log.error("eSewa success for %s with product_code %r", uuid, payload.get("product_code"))
        return _page(request, c, title="Could not verify payment", tone="error",
                     status_code=400, message="This payment was made to another merchant.")
    order = c.orders.get(payment.order_id)
    if order is None:
        return _result_for(request, c, None, uuid)
    # (4) status API with OUR order total, (5) Decimal amount + COMPLETE check in apply_check
    check = await client.status(uuid, order.total)
    view = await svc.apply_check(payment, check)
    return _result_for(request, c, view, uuid)


@router.get("/esewa/failure")
async def esewa_failure(c: ContainerDep, request: Request,
                        u: str = "", t: str | None = None) -> Response:
    not_yet = dict(title="Payment not confirmed", tone="wait",
                   message="We could not confirm your payment yet. If money was taken, it will "
                           "be confirmed automatically within a few minutes; otherwise go back "
                           "to the chat to try again.")
    svc = _service(c)
    provider = svc.provider(PaymentMethod.ESEWA) if svc else None
    payment = store.get_by_ref(c.session_factory, "esewa", u) if u else None
    order = c.orders.get(payment.order_id) if payment else None
    if (svc is None or not isinstance(provider, EsewaProvider) or payment is None
            or order is None
            or not verify_link_token(link_secret(c.settings), order.order_ref, t)):
        return _page(request, c, **not_yet)  # type: ignore[arg-type]
    check = await provider.client.status(payment.provider_ref, order.total)
    if check.status == "completed":
        view = await svc.apply_check(payment, check)
        return _result_for(request, c, view, payment.provider_ref)
    # NOT_FOUND = eSewa never saw a payment (the customer backed out): a definite answer.
    # Any other "unknown" (timeout, HTTP error) is not: leave the attempt open for reconcile.
    not_found = str(check.raw.get("status", "")).upper() == "NOT_FOUND"
    if check.status == "pending" or (check.status == "unknown" and not not_found):
        await svc.apply_check(payment, check)
        return _page(request, c, order=order, **not_yet)  # type: ignore[arg-type]
    view = await svc.apply_check(
        payment, ProviderCheck("cancelled", check.provider_txn_id, check.amount,
                               {**check.raw, "failure_url": True}))
    if view is not None and view.payment_status is PaymentStatus.FAILED:
        return _page(request, c, title="Payment cancelled", tone="error", order=view,
                     message="The eSewa payment was cancelled. Go back to the chat to try "
                             "again or pick another payment method.")
    return _result_for(request, c, view, payment.provider_ref)


# ------------------------------------------------------------------ Khalti

@router.get("/khalti/start/{order_ref}")
async def khalti_start(c: ContainerDep, request: Request,
                       order_ref: str, t: str | None = None) -> Response:
    checked = _check_link(request, c, order_ref, t, PaymentMethod.KHALTI)
    if not isinstance(checked, OrderView):
        return checked
    order = checked
    svc = _service(c)
    provider = svc.provider(PaymentMethod.KHALTI) if svc else None
    if not isinstance(provider, KhaltiProvider):
        return _page(request, c, title="Not available", tone="error", order=order,
                     status_code=503, message="Khalti is not available right now.")
    try:
        url = await provider.open_session(order)
    except PaymentError as exc:
        log.error("Khalti start failed for %s: %s", order.order_ref, exc)
        return _page(request, c, title="Khalti not reachable", tone="error", order=order,
                     status_code=502,
                     message="We could not open Khalti right now. Try the link again in a "
                             "minute, or type \"change\" in the chat to pick another method.")
    c.orders.set_payment_pending(order.id)
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store"})


@router.get("/khalti/return")
async def khalti_return(c: ContainerDep, request: Request, pidx: str = "") -> Response:
    # query values (status, amount, transaction_id ...) are never trusted: lookup decides
    svc = _service(c)
    payment = store.get_by_ref(c.session_factory, "khalti", pidx) if pidx else None
    if svc is None or payment is None:
        return _page(request, c, title="Payment not found", tone="error", status_code=404,
                     message="We could not find this payment.")
    check = await svc.check_payment(payment)
    if check is None:
        return _result_for(request, c, c.orders.get(payment.order_id), pidx)
    view = await svc.apply_check(payment, check)
    if view is not None and check.status in ("cancelled", "expired") \
            and view.payment_status is PaymentStatus.FAILED:
        return _page(request, c, title="Payment not completed", tone="error", order=view,
                     message="The Khalti payment was cancelled or expired. Go back to the chat "
                             "to try again or pick another payment method.")
    return _result_for(request, c, view, pidx)


# ------------------------------------------------------------------ Fonepay

@router.get("/fonepay/qr.png")
async def fonepay_qr(c: ContainerDep) -> Response:
    path = Path(c.settings.fonepay_qr_image)
    if not path.is_file():
        return Response("Not Found", status_code=404, media_type="text/plain")
    media = mimetypes.guess_type(path.name)[0] or "image/png"
    return FileResponse(path, media_type=media, headers={"Cache-Control": "public, max-age=300"})
