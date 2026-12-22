"""Channel registry: the Notifier that routes outbound messages to the right adapter."""
from __future__ import annotations

import logging

import httpx
from sqlalchemy.orm import sessionmaker

from app.channels.base import ChannelAdapter
from app.channels.instagram import InstagramAdapter
from app.channels.messenger import MessengerAdapter
from app.channels.whatsapp import WhatsAppAdapter
from app.channels.whatsapp_web import WhatsAppWebAdapter
from app.config import Settings
from app.contracts import Channel, Notifier, OutgoingMessage
from app.core.budget import MessageBudget
from app.core.clock import utcnow
from app.db import repo

log = logging.getLogger(__name__)

WEBHOOK_CHANNELS = (Channel.MESSENGER, Channel.INSTAGRAM, Channel.WHATSAPP)


def build_adapters(settings: Settings, http: httpx.AsyncClient) -> dict[Channel, ChannelAdapter]:
    """One adapter per channel (enabled or not; callers check `.enabled`).

    WhatsApp uses the official Cloud API unless WHATSAPP_PROVIDER=web_bridge.
    """
    whatsapp: ChannelAdapter = (WhatsAppWebAdapter(settings, http)
                                if settings.whatsapp_web_bridge
                                else WhatsAppAdapter(settings, http))
    return {
        Channel.MESSENGER: MessengerAdapter(settings, http),
        Channel.INSTAGRAM: InstagramAdapter(settings, http),
        Channel.WHATSAPP: whatsapp,
    }


class ChannelRegistry:
    """Notifier over the three Meta adapters with budget, lean mode and 24 h window checks."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient,
                 session_factory: sessionmaker, budget: MessageBudget,
                 adapters: dict[Channel, ChannelAdapter] | None = None) -> None:
        self.settings = settings
        self.http = http
        self.session_factory = session_factory
        self.budget = budget
        self.adapters = adapters if adapters is not None else build_adapters(settings, http)
        self.clock = utcnow

    def adapter(self, channel: Channel) -> ChannelAdapter | None:
        return self.adapters.get(channel)

    def _within_window(self, channel: Channel, user_id: str) -> bool:
        with self.session_factory() as db:
            return repo.within_window(db, channel, user_id, self.clock())

    def _metered(self, channel: Channel) -> bool:
        """Meta channels have a 24 h window; the WhatsApp web bridge has none."""
        return channel is not Channel.WHATSAPP or self.settings.whatsapp_metered

    def _hard_stopped(self, channel: Channel) -> bool:
        if (channel is not Channel.WHATSAPP or not self.settings.whatsapp_hard_stop
                or not self.settings.whatsapp_metered):
            return False
        return self.budget.used_this_month(channel) >= self.settings.whatsapp_monthly_free

    async def send(self, channel: Channel, user_id: str,
                   messages: list[OutgoingMessage]) -> bool:
        if channel is Channel.CLI:
            return True
        if channel is Channel.WEB:
            return await self._send_web(user_id, messages)
        adapter = self.adapter(channel)
        if adapter is None or not adapter.enabled:
            log.warning("send to disabled channel %s refused", channel)
            return False
        if self.budget.lean_mode(channel):
            kept = [m for m in messages if not m.optional]
            if len(kept) != len(messages):
                log.info("lean mode: dropped %d optional %s message(s)",
                         len(messages) - len(kept), channel)
            messages = kept
        if not messages:
            return True
        if self._hard_stopped(channel):
            log.error("WhatsApp monthly free quota used and WHATSAPP_HARD_STOP=true; not sending")
            return False
        try:
            in_window = (not self._metered(channel)) or self._within_window(channel, user_id)
        except Exception:
            log.exception("24 h window check failed")
            in_window = False
        if not in_window:
            log.info("%s: outside the 24 h window, message not sent", channel)
            return False

        all_ok = True
        for msg in messages:
            results = await adapter.send_detailed(user_id, msg)
            for res in results:
                try:
                    self.budget.record(channel, user_id, res.kind, res.ok, error=res.error)
                except Exception:
                    log.exception("could not record outbound message")
            if any(not r.ok for r in results):
                all_ok = False
                break          # keep the conversation order: do not send the next message
        return all_ok


    async def _send_web(self, phone: str, messages: list[OutgoingMessage]) -> bool:
        """Web store customers hear from us on WhatsApp, at the phone they typed at checkout.

        Only when WHATSAPP_NOTIFY_WEB_ORDERS is on and WhatsApp is set up; chat buttons are
        dropped (the customer has no chat session to answer them in). A Cloud API number can
        only write inside the 24 h window, so a customer who never wrote to it gets nothing:
        the tracking page is the source of truth either way.
        """
        if not self.settings.whatsapp_notify_web_orders or not self.settings.whatsapp_enabled:
            return False
        if not (len(phone) == 10 and phone.isdigit()):
            return False
        user_id = "977" + phone
        if not self._metered(Channel.WHATSAPP):
            # The QR-linked number has no 24 h window, but writing first to a stranger (any
            # number typed at checkout) gets linked numbers banned. Only write to people who
            # have messaged the kitchen before.
            try:
                with self.session_factory() as db:
                    known = repo.within_window(db, Channel.WHATSAPP, user_id, self.clock(),
                                               hours=24 * 90)
            except Exception:
                log.exception("known-customer check failed")
                known = False
            if not known:
                log.info("web order: customer never wrote to us on WhatsApp, no notice sent")
                return False
        plain = [OutgoingMessage(text=m.text, url_button=m.url_button, optional=m.optional)
                 for m in messages]
        try:
            return await self.send(Channel.WHATSAPP, "977" + phone, plain)
        except Exception:
            log.exception("WhatsApp notice for a web order failed")
            return False


def build_notifier(settings: Settings, http: httpx.AsyncClient,
                   session_factory: sessionmaker, budget: MessageBudget) -> Notifier:
    return ChannelRegistry(settings, http, session_factory, budget)
