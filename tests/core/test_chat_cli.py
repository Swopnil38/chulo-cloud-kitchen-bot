"""Terminal chat simulator with scripted stdin."""
from __future__ import annotations

import io

from app.contracts import Channel, Option, OutgoingMessage
from scripts import chat_cli

SCRIPT = """namaste
1
1
1
2
/CART:checkout
Sita Sharma
/PHONE:use_wa
Baneshwor, near Everest Bank
1
/CONFIRM:yes
:state
:cart
status
:quit
"""


def test_full_order_through_cli(settings) -> None:
    out = io.StringIO()
    code = chat_cli.main(["--channel", "whatsapp", "--no-llm", "--reset"], settings=settings,
                         inp=io.StringIO(SCRIPT), out=out)
    text = out.getvalue()
    assert code == 0
    assert "you> namaste" in text
    assert "bot> Namaste 🙏" in text
    assert "Added 2 × Chicken Steam Momo." in text
    assert "Order *CK-" in text
    assert "please keep *Rs 540* ready" in text
    assert "[would send 1 WhatsApp API call]" in text
    assert "state=order_placed" in text
    assert "] total=0" in text
    assert "is confirmed" in text


def test_reset_starts_fresh(settings) -> None:
    chat_cli.main(["--no-llm"], settings=settings, inp=io.StringIO("/ITEM:DRK-COKE\n"),
                  out=io.StringIO())
    out = io.StringIO()
    chat_cli.main(["--no-llm", "--reset"], settings=settings, inp=io.StringIO(":state\n"),
                  out=out)
    assert "state=idle" in out.getvalue()


def test_whatsapp_call_count() -> None:
    img = OutgoingMessage(text="qr", image_path="/pay/fonepay/qr.png",
                          options=[Option("PAID:fonepay", "I have paid")])
    assert chat_cli.whatsapp_calls([img]) == 2
    assert chat_cli.whatsapp_calls([OutgoingMessage(text="a"), OutgoingMessage(text="b")]) == 2


def test_default_users() -> None:
    assert set(chat_cli.DEFAULT_USERS) == set(Channel) - {Channel.WEB}  # web is not a chat
