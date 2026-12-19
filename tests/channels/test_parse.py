"""Inbound webhook parsing for Messenger, Instagram and WhatsApp fixtures."""
from __future__ import annotations

import pytest

from app.channels.instagram import InstagramAdapter
from app.channels.messenger import MessengerAdapter
from app.channels.whatsapp import WhatsAppAdapter
from app.contracts import Channel


@pytest.fixture
def messenger(meta_settings, http):
    return MessengerAdapter(meta_settings, http)


@pytest.fixture
def instagram(meta_settings, http):
    return InstagramAdapter(meta_settings, http)


@pytest.fixture
def whatsapp(meta_settings, http):
    return WhatsAppAdapter(meta_settings, http)


# ---------------------------------------------------------------- Messenger

def test_messenger_text(messenger, load_fixture):
    [msg] = messenger.parse(load_fixture("messenger_text"))
    assert msg.channel is Channel.MESSENGER
    assert msg.kind == "text"
    assert msg.text == "2 chicken momo"
    assert msg.user_id == "7000000000000001"
    assert msg.message_id == "m_text1"
    assert msg.timestamp is not None and msg.timestamp.year == 2025


def test_messenger_quick_reply_is_payload(messenger, load_fixture):
    [msg] = messenger.parse(load_fixture("messenger_quick_reply"))
    assert (msg.kind, msg.payload, msg.text) == ("payload", "CAT:momo", "Momo")


def test_messenger_postback_is_payload(messenger, load_fixture):
    [msg] = messenger.parse(load_fixture("messenger_postback"))
    assert (msg.kind, msg.payload, msg.message_id) == ("payload", "MENU", "m_pb1")


def test_messenger_image_is_media(messenger, load_fixture):
    [msg] = messenger.parse(load_fixture("messenger_image"))
    assert msg.kind == "media"
    assert msg.media_id == "https://example.com/paid.jpg"


def test_messenger_sticker_is_not_a_payment_screenshot(messenger, load_fixture):
    [msg] = messenger.parse(load_fixture("messenger_sticker"))
    assert msg.kind == "unsupported"


@pytest.mark.parametrize("name", ["messenger_echo", "messenger_delivery_read"])
def test_messenger_ignored_events(messenger, load_fixture, name):
    assert messenger.parse(load_fixture(name)) == []


def test_messenger_ignores_other_objects(messenger, load_fixture):
    assert messenger.parse(load_fixture("instagram_text")) == []
    assert messenger.parse({"object": "page"}) == []
    assert messenger.parse({"object": "page", "entry": [None, {"messaging": [None, {}]}]}) == []


def test_messenger_message_id_fallback(messenger):
    payload = {"object": "page", "entry": [{"id": "1", "messaging": [
        {"sender": {"id": "55"}, "timestamp": 123, "message": {"text": "hi"}}]}]}
    [msg] = messenger.parse(payload)
    assert msg.message_id == "55:123"


# ---------------------------------------------------------------- Instagram

def test_instagram_text(instagram, load_fixture):
    [msg] = instagram.parse(load_fixture("instagram_text"))
    assert msg.channel is Channel.INSTAGRAM
    assert (msg.kind, msg.text, msg.user_id) == ("text", "namaste", "8000000000000001")


def test_instagram_quick_reply_and_postback(instagram, load_fixture):
    [qr] = instagram.parse(load_fixture("instagram_quick_reply"))
    [pb] = instagram.parse(load_fixture("instagram_postback"))
    assert (qr.kind, qr.payload) == ("payload", "CART:checkout")
    assert (pb.kind, pb.payload) == ("payload", "MENU")


def test_instagram_image(instagram, load_fixture):
    [msg] = instagram.parse(load_fixture("instagram_image"))
    assert msg.kind == "media"


@pytest.mark.parametrize("name", ["instagram_echo", "instagram_read_reaction"])
def test_instagram_ignored_events(instagram, load_fixture, name):
    assert instagram.parse(load_fixture(name)) == []


def test_instagram_changes_shape(instagram, load_fixture):
    [msg] = instagram.parse(load_fixture("instagram_changes"))
    assert (msg.kind, msg.text) == ("text", "menu")


# ---------------------------------------------------------------- WhatsApp

def test_whatsapp_text_with_profile(whatsapp, load_fixture):
    [msg] = whatsapp.parse(load_fixture("whatsapp_text"))
    assert msg.channel is Channel.WHATSAPP
    assert msg.kind == "text"
    assert msg.text == "2 chicken momo ra 1 coke"
    assert msg.user_id == "9779800000001"
    assert msg.profile_name == "Sita Sharma"
    assert msg.message_id.startswith("wamid.")


def test_whatsapp_button_reply(whatsapp, load_fixture):
    [msg] = whatsapp.parse(load_fixture("whatsapp_button_reply"))
    assert (msg.kind, msg.payload, msg.text) == ("payload", "QTY:2", "2")


def test_whatsapp_list_reply(whatsapp, load_fixture):
    [msg] = whatsapp.parse(load_fixture("whatsapp_list_reply"))
    assert (msg.kind, msg.payload) == ("payload", "ITEM:MOMO-CHK-STEAM")


def test_whatsapp_template_button(whatsapp, load_fixture):
    [msg] = whatsapp.parse(load_fixture("whatsapp_template_button"))
    assert (msg.kind, msg.payload) == ("payload", "STATUS")


def test_whatsapp_image(whatsapp, load_fixture):
    [msg] = whatsapp.parse(load_fixture("whatsapp_image"))
    assert (msg.kind, msg.media_id) == ("media", "1234567890")


def test_whatsapp_audio_unsupported(whatsapp, load_fixture):
    [msg] = whatsapp.parse(load_fixture("whatsapp_audio"))
    assert msg.kind == "unsupported"


@pytest.mark.parametrize("name", ["whatsapp_statuses", "whatsapp_reaction"])
def test_whatsapp_ignored(whatsapp, load_fixture, name):
    assert whatsapp.parse(load_fixture(name)) == []


def test_whatsapp_ignores_other_objects_and_garbage(whatsapp, load_fixture):
    assert whatsapp.parse(load_fixture("messenger_text")) == []
    assert whatsapp.parse({"object": "whatsapp_business_account",
                           "entry": [{"changes": [None, {"value": {"messages": [
                               None, {"type": "text"}]}}]}]}) == []
