"""Outbound rendering: request bodies and channel limits."""
from __future__ import annotations

import pytest

from app.channels.base import strip_bold, truncate, truncate_utf8
from app.channels.instagram import InstagramAdapter
from app.channels.messenger import MessengerAdapter
from app.channels.whatsapp import WhatsAppAdapter
from app.contracts import Option, OutgoingMessage, UrlButton

USER = "9779800000001"


def opts(n: int, *, desc: bool = False) -> list[Option]:
    return [Option(id=f"CAT:c{i}", title=f"Option {i}",
                   description=f"Rs {100 + i} · tasty" if desc else None) for i in range(1, n + 1)]


@pytest.fixture
def wa(meta_settings, http):
    return WhatsAppAdapter(meta_settings, http)


@pytest.fixture
def fb(meta_settings, http):
    return MessengerAdapter(meta_settings, http)


@pytest.fixture
def ig(meta_settings, http):
    return InstagramAdapter(meta_settings, http)


# ---------------------------------------------------------------- helpers

def test_truncate_adds_ellipsis():
    assert truncate("abcdef", 10) == "abcdef"
    assert truncate("abcdefghijk", 5) == "abcd…"
    assert len(truncate("x" * 50, 20)) == 20
    assert truncate("abc", 0) == ""


def test_truncate_utf8_never_splits_devanagari():
    text = "नमस्ते " * 300
    cut = truncate_utf8(text, 1000)
    assert len(cut.encode("utf-8")) <= 1000
    cut.encode("utf-8").decode("utf-8")   # valid UTF-8
    assert cut.endswith("…")
    assert truncate_utf8("short", 1000) == "short"


# ---------------------------------------------------------------- WhatsApp

def test_wa_plain_text(wa):
    [body] = wa.render(USER, OutgoingMessage(text="Namaste!"))
    assert body == {"messaging_product": "whatsapp", "recipient_type": "individual",
                    "to": USER, "type": "text",
                    "text": {"body": "Namaste!", "preview_url": False}}


def test_wa_text_limit(wa):
    [body] = wa.render(USER, OutgoingMessage(text="a" * 5000))
    assert len(body["text"]["body"]) == 4096


def test_wa_reply_buttons(wa):
    msg = OutgoingMessage(text="How many?", options=[
        Option("QTY:1", "1"), Option("QTY:2", "2"), Option("QTY:3", "3")])
    [body] = wa.render(USER, msg)
    inter = body["interactive"]
    assert body["type"] == "interactive" and inter["type"] == "button"
    assert inter["body"] == {"text": "How many?"}
    assert inter["action"]["buttons"] == [
        {"type": "reply", "reply": {"id": "QTY:1", "title": "1"}},
        {"type": "reply", "reply": {"id": "QTY:2", "title": "2"}},
        {"type": "reply", "reply": {"id": "QTY:3", "title": "3"}},
    ]


def test_wa_button_titles_truncated_and_unique(wa):
    msg = OutgoingMessage(text="x", style="buttons", options=[
        Option("A", "A very long button title indeed"),
        Option("B", "A very long button title indeed")])
    [body] = wa.render(USER, msg)
    titles = [b["reply"]["title"] for b in body["interactive"]["action"]["buttons"]]
    assert all(len(t) <= 20 for t in titles)
    assert len(set(titles)) == 2


def test_wa_descriptions_force_list(wa):
    [body] = wa.render(USER, OutgoingMessage(text="Pick", options=opts(2, desc=True)))
    assert body["interactive"]["type"] == "list"


def test_wa_four_options_buttons_style_falls_back_to_list(wa):
    [body] = wa.render(USER, OutgoingMessage(text="Cart", style="buttons", options=opts(4)))
    assert body["interactive"]["type"] == "list"


def test_wa_list_limits(wa):
    msg = OutgoingMessage(text="b" * 2000, header="H" * 80, footer="F" * 80,
                          list_button="A very long list button", options=[
                              Option(f"ITEM:{i}", "T" * 20, "D" * 90) for i in range(12)])
    [body] = wa.render(USER, msg)
    inter = body["interactive"]
    assert inter["type"] == "list"
    assert len(inter["body"]["text"]) == 2000          # list bodies allow 4096
    assert len(inter["header"]["text"]) == 60 and inter["header"]["type"] == "text"
    assert len(inter["footer"]["text"]) == 60
    assert len(inter["action"]["button"]) <= 20
    [section] = inter["action"]["sections"]
    assert len(section["title"]) <= 24
    assert len(section["rows"]) == 10
    for row in section["rows"]:
        assert len(row["title"]) <= 24 and len(row["description"]) <= 72


def test_wa_list_section_default_title(wa):
    [body] = wa.render(USER, OutgoingMessage(text="Menu", style="list", options=opts(2)))
    section = body["interactive"]["action"]["sections"][0]
    assert section["title"] == "Options"
    assert body["interactive"]["action"]["button"] == "Choose"


def test_wa_cta_url(wa):
    msg = OutgoingMessage(text="Pay Rs 640 with eSewa",
                          url_button=UrlButton("Pay with eSewa now please", "https://x.np/p"))
    [body] = wa.render(USER, msg)
    inter = body["interactive"]
    assert inter["type"] == "cta_url"
    assert inter["action"]["name"] == "cta_url"
    params = inter["action"]["parameters"]
    assert len(params["display_text"]) <= 20 and params["url"] == "https://x.np/p"


def test_wa_url_with_options_is_one_call(wa):
    msg = OutgoingMessage(text="Pay Rs 640", url_button=UrlButton("Pay now", "https://x.np/p"),
                          options=[Option("PAY:change", "Other method")])
    [body] = wa.render(USER, msg)
    assert body["interactive"]["type"] == "button"
    assert "https://x.np/p" in body["interactive"]["body"]["text"]


def test_wa_list_body_limit_is_4096(wa):
    [body] = wa.render(USER, OutgoingMessage(text="b" * 5000, style="list", options=opts(2)))
    assert len(body["interactive"]["body"]["text"]) == 4096


def test_wa_long_text_keeps_payment_link_with_buttons(wa):
    url = "https://pay.example/esewa/ORD-123456"
    msg = OutgoingMessage(text="s" * 1000, url_button=UrlButton("Pay now", url),
                          options=[Option("PAY:change", "Other method")])
    [body] = wa.render(USER, msg)
    text = body["interactive"]["body"]["text"]
    assert len(text) <= 1024
    assert text.endswith(f"Pay now: {url}")


def test_wa_image_with_caption_single_call(wa):
    [body] = wa.render(USER, OutgoingMessage(text="Scan to pay", image_path="/pay/fonepay/qr.png"))
    assert body["type"] == "image"
    assert body["image"] == {"link": "https://bot.example.com/pay/fonepay/qr.png",
                             "caption": "Scan to pay"}


def test_wa_image_with_options_is_two_calls(wa):
    msg = OutgoingMessage(text="Scan and pay", image_path="/pay/fonepay/qr.png",
                          options=[Option("PAID:fonepay", "I have paid"),
                                   Option("PAY:change", "Other method")])
    image, buttons = wa.render(USER, msg)
    assert image["type"] == "image" and "caption" not in image["image"]
    assert buttons["interactive"]["type"] == "button"
    assert buttons["interactive"]["body"]["text"] == "Scan and pay"


# ---------------------------------------------------------------- Messenger

def test_fb_text_quick_replies(fb):
    [body] = fb.render("P1", OutgoingMessage(text="How many?", options=[
        Option("QTY:1", "1"), Option("QTY:2", "2")]))
    assert body["recipient"] == {"id": "P1"}
    assert body["messaging_type"] == "RESPONSE"
    assert body["message"]["text"] == "How many?"
    assert body["message"]["quick_replies"] == [
        {"content_type": "text", "title": "1", "payload": "QTY:1"},
        {"content_type": "text", "title": "2", "payload": "QTY:2"}]


def test_fb_descriptions_become_numbered_lines(fb):
    [body] = fb.render("P1", OutgoingMessage(text="Menu", options=opts(10, desc=True)))
    text = body["message"]["text"]
    assert "1. Option 1 - Rs 101 · tasty" in text and "10. Option 10" in text
    assert len(body["message"]["quick_replies"]) == 10


def test_fb_limits(fb):
    long_title = Option("X", "Q" * 40)
    [body] = fb.render("P1", OutgoingMessage(text="t" * 3000, options=[long_title]))
    assert len(body["message"]["text"]) == 2000
    assert len(body["message"]["quick_replies"][0]["title"]) == 20


def test_fb_url_button_template(fb):
    msg = OutgoingMessage(text="Pay Rs 640", url_button=UrlButton("Pay with Khalti", "https://k"))
    [body] = fb.render("P1", msg)
    payload = body["message"]["attachment"]["payload"]
    assert payload["template_type"] == "button"
    assert payload["text"] == "Pay Rs 640"
    assert payload["buttons"] == [{"type": "web_url", "url": "https://k",
                                   "title": "Pay with Khalti"}]


def test_fb_long_url_text_is_split(fb):
    msg = OutgoingMessage(text="s" * 900, url_button=UrlButton("Pay", "https://k"),
                          options=[Option("PAY:change", "Other method")])
    text_body, template = fb.render("P1", msg)
    assert len(text_body["message"]["text"]) == 900
    assert len(template["message"]["attachment"]["payload"]["text"]) <= 640
    assert template["message"]["quick_replies"][0]["payload"] == "PAY:change"


def test_fb_image_then_text(fb):
    image, text = fb.render("P1", OutgoingMessage(text="Scan", image_path="/pay/fonepay/qr.png",
                                                  options=[Option("PAID:fonepay", "I have paid")]))
    assert image["message"]["attachment"] == {
        "type": "image", "payload": {"url": "https://bot.example.com/pay/fonepay/qr.png"}}
    assert text["message"]["text"] == "Scan"
    assert text["message"]["quick_replies"][0]["payload"] == "PAID:fonepay"


def test_fb_header_footer_in_text(fb):
    [body] = fb.render("P1", OutgoingMessage(text="Body", header="Menu", footer="Dhanyabad"))
    assert body["message"]["text"] == "Menu\n\nBody\n\nDhanyabad"


# ---------------------------------------------------------------- Instagram

def test_ig_text_limit_is_bytes(ig):
    [body] = ig.render("I1", OutgoingMessage(text="मोमो " * 400))
    assert len(body["message"]["text"].encode("utf-8")) <= 1000


def test_ig_url_appended_and_kept(ig):
    msg = OutgoingMessage(text="क" * 600, url_button=UrlButton("Pay", "https://pay.example/xyz"),
                          options=[Option("PAY:change", "Other method")])
    [body] = ig.render("I1", msg)
    text = body["message"]["text"]
    assert text.endswith("Pay: https://pay.example/xyz")
    assert len(text.encode("utf-8")) <= 1000
    assert body["message"]["quick_replies"][0]["payload"] == "PAY:change"


def test_ig_image_key_by_mode(meta_settings, http):
    # Instagram Login docs: message.attachments (object); Messenger Platform: message.attachment
    msg = OutgoingMessage(text="Scan", image_path="/pay/fonepay/qr.png")
    image = {"type": "image", "payload": {"url": "https://bot.example.com/pay/fonepay/qr.png"}}
    ig_login = InstagramAdapter(meta_settings, http)
    assert ig_login.render("I1", msg)[0]["message"] == {"attachments": image}
    fb_login = InstagramAdapter(meta_settings.model_copy(
        update={"instagram_api_mode": "facebook_login"}), http)
    assert fb_login.render("I1", msg)[0]["message"] == {"attachment": image}


def test_ig_image_options_follow_on_text(meta_settings, http):
    msg = OutgoingMessage(text="Scan", image_path="/pay/fonepay/qr.png",
                          options=[Option("PAID:fonepay", "I have paid")])
    image, text = InstagramAdapter(meta_settings, http).render("I1", msg)
    assert "attachments" in image["message"]
    assert text["message"]["text"] == "Scan"
    assert text["message"]["quick_replies"][0]["payload"] == "PAID:fonepay"


def test_ig_endpoints_by_mode(meta_settings, http):
    ig_login = InstagramAdapter(meta_settings, http)
    assert ig_login.endpoint() == "https://graph.instagram.com/v26.0/me/messages"
    fb_login = InstagramAdapter(meta_settings.model_copy(
        update={"instagram_api_mode": "facebook_login", "meta_graph_version": "27.0"}), http)
    assert fb_login.endpoint() == "https://graph.facebook.com/v27.0/me/messages"


def test_endpoints_use_configured_version(meta_settings, http):
    s = meta_settings.model_copy(update={"meta_graph_version": "v27.0"})
    assert WhatsAppAdapter(s, http).endpoint() == \
        "https://graph.facebook.com/v27.0/100000000000003/messages"
    assert MessengerAdapter(s, http).endpoint() == "https://graph.facebook.com/v27.0/me/messages"


# ---------------------------------------------------------------- bold markers

def test_strip_bold_removes_whatsapp_markers():
    assert strip_bold("Order *CK-007* is *confirmed*") == "Order CK-007 is confirmed"
    assert strip_bold("*Total: Rs 640*") == "Total: Rs 640"


def test_strip_bold_keeps_lone_and_spaced_asterisks():
    assert strip_bold("2 * 3 = 6") == "2 * 3 = 6"
    assert strip_bold("rating 5*") == "rating 5*"
    assert strip_bold("a ** b") == "a ** b"
    assert strip_bold("*one\ntwo*") == "*one\ntwo*"


def test_wa_keeps_bold_markers(wa):
    [body] = wa.render(USER, OutgoingMessage(text="Order *CK-1* ok"))
    assert body["text"]["body"] == "Order *CK-1* ok"


def test_fb_strips_bold_markers(fb):
    msg = OutgoingMessage(text="Tap *View Menu*", header="*Your cart*", footer="*menu*",
                          options=[Option("A", "*Momo*")])
    [body] = fb.render(USER, msg)
    text = body["message"]["text"]
    assert "*" not in text and "View Menu" in text and "Your cart" in text
    assert body["message"]["quick_replies"][0]["title"] == "Momo"


def test_fb_url_template_strips_bold(fb):
    msg = OutgoingMessage(text="Pay for *CK-1*", url_button=UrlButton("Pay", "https://x.test/p"))
    [body] = fb.render(USER, msg)
    assert body["message"]["attachment"]["payload"]["text"] == "Pay for CK-1"


def test_ig_strips_bold_markers(ig):
    [body] = ig.render(USER, OutgoingMessage(text="Order *CK-1* is *confirmed*"))
    assert body["message"]["text"] == "Order CK-1 is confirmed"


def test_ig_url_text_strips_bold_but_keeps_url(ig):
    url = "https://x.test/pay/a*b*c"
    msg = OutgoingMessage(text="Pay for *CK-1*", url_button=UrlButton("Pay", url))
    [body] = ig.render(USER, msg)
    assert body["message"]["text"].startswith("Pay for CK-1")
    assert body["message"]["text"].endswith(url)
