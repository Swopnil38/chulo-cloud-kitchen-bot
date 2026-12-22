"""Kitchen screen: auth, CSRF, board rendering and every action."""
from __future__ import annotations

import asyncio
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.contracts import OrderStatus, PaymentMethod, PaymentStatus
from app.core.orders import DOUBLE_PAYMENT_ALERT
from app.kitchen.sink import build_order_sink
from app.main import create_app
from tests.payments.conftest import make_order

AUTH = ("kitchen", "test")
ORIGIN = {"Origin": "http://testserver"}


@pytest.fixture
def kc(make_container, settings):
    return make_container(sink=build_order_sink(settings))


@pytest.fixture
def web(kc) -> Iterator[TestClient]:
    with TestClient(create_app(kc), follow_redirects=False) as c:
        yield c


def _post(web, path, data=None, headers=ORIGIN, auth=AUTH):
    return web.post(path, data=data or {}, headers=headers, auth=auth)


def _confirmed(kc, user="9779800000001"):
    order = make_order(kc, PaymentMethod.COD, user=user)
    return asyncio.run(kc.orders.confirm_cod(order.id))


# ---------------------------------------------------------------- security

@pytest.mark.parametrize("auth", [None, ("kitchen", "wrong"), ("admin", "test")])
def test_board_requires_basic_auth(web, auth) -> None:
    r = web.get("/kitchen", auth=auth)
    assert r.status_code == 401
    assert r.headers["www-authenticate"].startswith("Basic")


def test_empty_password_never_disables_auth(kc) -> None:
    kc.settings.kitchen_password = ""
    with TestClient(create_app(kc)) as c:
        # the app generated a password at startup
        assert kc.settings.kitchen_password
        assert c.get("/kitchen", auth=("kitchen", "")).status_code == 401
        assert c.get("/kitchen", auth=("kitchen", kc.settings.kitchen_password)).status_code == 200


@pytest.mark.parametrize("headers", [
    {}, {"Origin": "http://evil.example"}, {"Referer": "http://evil.example/kitchen"},
    {"Origin": "null"},
])
def test_post_without_same_origin_is_403(web, kc, headers) -> None:
    order = _confirmed(kc)
    r = _post(web, f"/kitchen/orders/{order.id}/status", {"status": "preparing"},
              headers=headers)
    assert r.status_code == 403
    assert kc.orders.get(order.id).status is OrderStatus.CONFIRMED


def test_referer_from_same_host_is_accepted(web, kc) -> None:
    order = _confirmed(kc)
    r = _post(web, f"/kitchen/orders/{order.id}/status", {"status": "preparing"},
              headers={"Referer": "http://testserver/kitchen"})
    assert r.status_code == 303


def test_post_requires_auth_before_csrf(web, kc) -> None:
    order = _confirmed(kc)
    assert _post(web, f"/kitchen/orders/{order.id}/cancel", auth=None).status_code == 401


# ---------------------------------------------------------------- board

def test_board_renders_columns_badges_and_alerts(web, kc) -> None:
    cod = _confirmed(kc)
    fone = make_order(kc, PaymentMethod.FONEPAY, user="9779800000002")
    asyncio.run(kc.payments.start(fone))
    kc.orders.set_payment_claimed(fone.id)
    r = web.get("/kitchen", auth=AUTH)
    assert r.status_code == 200
    html = r.text
    assert '<meta http-equiv="refresh" content="10;url=/kitchen">' in html
    for label in ("Awaiting payment", "New", "Preparing", "Ready", "Out for delivery"):
        assert f"<h2>{label}</h2>" in html
    assert cod.order_ref[-3:] in html and "COD Rs 540" in html
    assert "FONEPAY CLAIMED - verify" in html
    assert f"/kitchen/orders/{fone.id}/confirm-payment" in html
    assert "Start preparing" in html
    assert 'href="tel:9800000001"' in html
    assert "Printer: ok" in html
    assert "<link" not in html and "<script src" not in html


def test_board_escapes_customer_text(web, kc) -> None:
    from app.contracts import Channel
    from app.core.cart import Cart

    cart = Cart()
    cart.add("MOMO-CHK-STEAM", 2)
    kc.orders.create_order(channel=Channel.WHATSAPP, user_id="9779800000009", cart=cart,
                           name="<script>alert(1)</script>", phone="9800000009",
                           address="<img src=x onerror=alert(1)>", note="<b>hi</b>",
                           method=PaymentMethod.ESEWA)
    html = web.get("/kitchen", auth=AUTH).text
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<img src=x" not in html


def test_board_flash_messages(web) -> None:
    html = web.get("/kitchen", params={"msg": "Saved <b>", "err": "Bad"}, auth=AUTH).text
    assert 'class="flash"' in html and "Saved &lt;b&gt;" in html
    assert 'class="flash err"' in html


# ---------------------------------------------------------------- actions

def test_status_flow_to_delivered(web, kc) -> None:
    order = _confirmed(kc)
    for target in ("preparing", "ready", "out_for_delivery", "delivered"):
        r = _post(web, f"/kitchen/orders/{order.id}/status", {"status": target})
        assert r.status_code == 303 and r.headers["location"].startswith("/kitchen?msg=")
    view = kc.orders.get(order.id)
    assert view.status is OrderStatus.DELIVERED
    assert view.payment_status is PaymentStatus.PAID  # COD collected
    html = web.get("/kitchen", auth=AUTH).text
    assert "Finished today (1)" in html


def test_invalid_transition_shows_error(web, kc) -> None:
    order = _confirmed(kc)
    r = _post(web, f"/kitchen/orders/{order.id}/status", {"status": "delivered"})
    assert "err=" in r.headers["location"]
    r = _post(web, f"/kitchen/orders/{order.id}/status", {"status": "bogus"})
    assert "err=" in r.headers["location"]
    assert kc.orders.get(order.id).status is OrderStatus.CONFIRMED
    assert _post(web, "/kitchen/orders/999/status", {"status": "ready"}).status_code == 404


def test_cancel(web, kc) -> None:
    order = _confirmed(kc)
    r = _post(web, f"/kitchen/orders/{order.id}/cancel")
    assert r.status_code == 303
    assert kc.orders.get(order.id).status is OrderStatus.CANCELLED
    r = _post(web, f"/kitchen/orders/{order.id}/status", {"status": "preparing"})
    assert "err=" in r.headers["location"]


def test_fonepay_confirm_payment_prints_and_confirms(web, kc, settings) -> None:
    order = make_order(kc, PaymentMethod.FONEPAY)
    asyncio.run(kc.payments.start(order))
    r = _post(web, f"/kitchen/orders/{order.id}/confirm-payment")
    assert r.status_code == 303 and "msg=" in r.headers["location"]
    view = kc.orders.get(order.id)
    assert view.payment_status is PaymentStatus.PAID and view.paid_ref == "staff"
    assert view.status is OrderStatus.CONFIRMED
    assert view.excel_written and view.print_count == 1
    assert len(list(Path(settings.tickets_dir).iterdir())) == 1
    # pressing again is harmless
    _post(web, f"/kitchen/orders/{order.id}/confirm-payment")
    assert kc.orders.get(order.id).payment_alert is None


def test_fonepay_reject_payment(web, kc) -> None:
    order = make_order(kc, PaymentMethod.FONEPAY)
    asyncio.run(kc.payments.start(order))
    kc.orders.set_payment_claimed(order.id)
    r = _post(web, f"/kitchen/orders/{order.id}/reject-payment")
    assert "msg=" in r.headers["location"]
    view = kc.orders.get(order.id)
    assert view.payment_status is PaymentStatus.FAILED and not view.payment_claimed
    assert "not completed" in kc.notifier.sent[-1][2][0].text


def test_fonepay_actions_refuse_orders_that_moved_to_another_method(web, kc) -> None:
    # a stale board card: the customer switched to eSewa and is paying right now
    order = make_order(kc, PaymentMethod.FONEPAY)
    asyncio.run(kc.payments.start(order))
    kc.orders.change_method(order.id, PaymentMethod.ESEWA)
    kc.orders.set_payment_pending(order.id)
    sent = len(kc.notifier.sent)
    for action in ("confirm-payment", "reject-payment"):
        r = _post(web, f"/kitchen/orders/{order.id}/{action}")
        assert "err=" in r.headers["location"]
    view = kc.orders.get(order.id)
    assert view.payment_status is PaymentStatus.PENDING
    assert view.status is OrderStatus.AWAITING_PAYMENT
    assert len(kc.notifier.sent) == sent


def test_fonepay_reject_twice_tells_the_customer_once(web, kc) -> None:
    order = make_order(kc, PaymentMethod.FONEPAY)
    asyncio.run(kc.payments.start(order))
    _post(web, f"/kitchen/orders/{order.id}/reject-payment")
    sent = len(kc.notifier.sent)
    r = _post(web, f"/kitchen/orders/{order.id}/reject-payment")
    assert "err=" in r.headers["location"]
    assert len(kc.notifier.sent) == sent


def test_clear_alert(web, kc) -> None:
    order = _confirmed(kc)
    asyncio.run(kc.orders.cancel(order.id, notify=False))
    asyncio.run(kc.orders.mark_paid(order.id, method=PaymentMethod.ESEWA, payment_ref="late"))
    assert kc.orders.get(order.id).payment_alert == DOUBLE_PAYMENT_ALERT
    assert DOUBLE_PAYMENT_ALERT in web.get("/kitchen", auth=AUTH).text
    _post(web, f"/kitchen/orders/{order.id}/clear-alert")
    assert kc.orders.get(order.id).payment_alert is None


def test_alert_on_a_finished_order_can_be_reached_and_cleared(web, kc) -> None:
    # finished orders have no card on the board: the alert must lead to a Clear button
    order = _confirmed(kc)
    asyncio.run(kc.orders.cancel(order.id, notify=False))
    asyncio.run(kc.orders.mark_paid(order.id, method=PaymentMethod.ESEWA, payment_ref="late"))
    board = web.get("/kitchen", auth=AUTH).text
    assert f'href="#o{order.id}"' not in board
    assert f'href="/kitchen/orders/{order.id}"' in board
    detail = web.get(f"/kitchen/orders/{order.id}", auth=AUTH).text
    assert f'action="/kitchen/orders/{order.id}/clear-alert"' in detail
    r = _post(web, f"/kitchen/orders/{order.id}/clear-alert")
    assert r.status_code == 303
    assert kc.orders.get(order.id).payment_alert is None


def test_reprint_success_and_failure(web, kc, settings) -> None:
    order = _confirmed(kc)
    r = _post(web, f"/kitchen/orders/{order.id}/reprint")
    assert "msg=" in r.headers["location"]
    assert kc.orders.get(order.id).print_count == 2
    # break the tickets folder: the failure is recorded and shown in red
    tickets = Path(settings.tickets_dir)
    for f in tickets.iterdir():
        f.unlink()
    tickets.rmdir()
    tickets.write_text("not a folder")
    r = _post(web, f"/kitchen/orders/{order.id}/reprint")
    assert "err=" in r.headers["location"]
    view = kc.orders.get(order.id)
    assert view.print_error
    html = web.get("/kitchen", auth=AUTH).text
    assert "Print failed" in html


def test_reprint_when_printing_off(make_container, settings) -> None:
    c = make_container(printer_backend="none")
    order = make_order(c, PaymentMethod.COD)
    asyncio.run(c.orders.confirm_cod(order.id))
    with TestClient(create_app(c), follow_redirects=False) as web:
        r = _post(web, f"/kitchen/orders/{order.id}/reprint")
        assert "err=Printing%20is%20turned%20off" in r.headers["location"]


def test_menu_reload_ok_and_invalid(web, kc, tmp_path) -> None:
    r = _post(web, "/kitchen/menu/reload")
    assert "Menu%20and%20messages%20reloaded" in r.headers["location"]
    bad = tmp_path / "bad.yaml"
    bad.write_text("categories: nope\n")
    old = kc.menu
    kc.settings.menu_file = str(bad)
    r = _post(web, "/kitchen/menu/reload")
    assert "err=" in r.headers["location"]
    assert kc.menu is old


def test_reload_keeps_old_wording_when_messages_are_broken(web, kc, tmp_path) -> None:
    from app.core import messages

    before = messages.current()
    bad = tmp_path / "messages.yaml"
    bad.write_text("hello: Hi {nobody}\n", encoding="utf-8")
    kc.settings.messages_file = str(bad)
    r = _post(web, "/kitchen/menu/reload")
    assert "Messages%20not%20loaded" in r.headers["location"]
    assert messages.current() is before


def test_export_downloads_month(web, kc) -> None:
    order = _confirmed(kc)
    from app.core.clock import to_local

    month = f"{to_local(order.confirmed_at, 'Asia/Kathmandu'):%Y-%m}"
    r = web.get("/kitchen/export", params={"month": month}, auth=AUTH)
    assert r.status_code == 200
    assert f"orders-{month}-export.xlsx" in r.headers["content-disposition"]
    path = Path(kc.settings.excel_dir) / f"orders-{month}-export.xlsx"
    refs = [row[0] for row in load_workbook(path)["Orders"].iter_rows(min_row=2,
                                                                       values_only=True)]
    assert refs == [order.order_ref]
    r = web.get("/kitchen/export", params={"month": "2026-13"}, auth=AUTH)
    assert r.status_code == 303 and "err=" in r.headers["location"]
    assert web.get("/kitchen/export", auth=AUTH).status_code == 200


def test_order_detail_lists_payment_attempts(web, kc) -> None:
    order = make_order(kc)
    kc.payments.provider(PaymentMethod.ESEWA).new_attempt(order)
    r = web.get(f"/kitchen/orders/{order.id}", auth=AUTH)
    assert r.status_code == 200
    assert f"{order.order_ref}-1" in r.text and "initiated" in r.text
    assert web.get("/kitchen/orders/9999", auth=AUTH).status_code == 404


def test_age_turns_late_after_30_minutes(web, kc) -> None:
    from datetime import timedelta

    from app.db.models import Order

    order = _confirmed(kc)
    with kc.session_factory() as db, db.begin():
        row = db.get(Order, order.id)
        row.confirmed_at = row.confirmed_at - timedelta(minutes=45)
    html = web.get("/kitchen", auth=AUTH).text
    assert re.search(r'class="ticket late"', html)
    assert ">45 min<" in html


def _referrer_policies(html: str) -> list[str]:
    return re.findall(r'<meta name="referrer" content="([^"]+)"', html)


@pytest.mark.parametrize("path", ["/kitchen", "/kitchen/orders/{id}"])
def test_kitchen_pages_let_the_browser_send_origin(web, kc, path) -> None:
    # with referrer policy "no-referrer" browsers send `Origin: null` on form POSTs,
    # which the CSRF guard rejects: every board button would answer 403
    order = _confirmed(kc)
    r = web.get(path.format(id=order.id), auth=AUTH)
    assert r.status_code == 200
    policies = _referrer_policies(r.text)
    assert policies == ["same-origin"]
    assert "no-referrer" not in r.headers.get("referrer-policy", "")


def test_board_fits_five_lanes_on_a_1024px_tablet(web) -> None:
    # a 10" kitchen tablet is 1024 px wide: the fifth lane must not hide off-screen
    html = web.get("/kitchen", auth=AUTH).text
    m = re.search(r"@media \(max-width: (\d+)px\) and \(min-width: (\d+)px\) \{\s*"
                  r"\.lanes \{ grid-auto-columns: minmax\((\d+)px, 1fr\); gap: (\d+)px; "
                  r"padding: \d+px (\d+)px", html)
    assert m, "tablet breakpoint for the lanes is missing"
    hi, lo, col, gap, pad = map(int, m.groups())
    assert lo <= 1024 <= hi
    assert 5 * col + 4 * gap + 2 * pad <= 1024


@pytest.mark.parametrize("path", ["/kitchen", "/kitchen/orders/{id}"])
def test_kitchen_pages_cannot_be_framed(web, kc, path) -> None:
    # a framed board posts with its own Origin, so only frame blocking stops clickjacking
    order = _confirmed(kc)
    r = web.get(path.format(id=order.id), auth=AUTH)
    assert r.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_board_keeps_scroll_position_across_refresh_and_actions(web) -> None:
    # after an action the URL is /kitchen?msg=..., so the auto-refresh to /kitchen is a new
    # navigation and the browser would jump to the top: the board restores its own scroll
    html = web.get("/kitchen", params={"msg": "x"}, auth=AUTH).text
    assert "sessionStorage" in html and "pagehide" in html and "scrollLeft" in html


def test_board_shows_customers_waiting_for_staff_and_resumes_bot(web, kc) -> None:
    from app.contracts import Channel, IncomingMessage

    asyncio.run(kc.engine.handle(IncomingMessage(
        channel=Channel.WHATSAPP, user_id="9779800000005", message_id="h-1", kind="text",
        text="talk to staff", profile_name="Ram")))
    page = web.get("/kitchen", auth=AUTH).text
    assert "Wants staff since" in page and "WhatsApp: Ram (9779800000005)" in page
    assert 'href="https://wa.me/9779800000005"' in page
    m = re.search(r'action="/kitchen/handoffs/(\d+)/resume"', page)
    assert m
    r = _post(web, f"/kitchen/handoffs/{m.group(1)}/resume")
    assert "Bot%20is%20answering" in r.headers["location"]
    assert "Wants staff" not in web.get("/kitchen", auth=AUTH).text
    r = _post(web, f"/kitchen/handoffs/{m.group(1)}/resume")
    assert "err=" in r.headers["location"]
