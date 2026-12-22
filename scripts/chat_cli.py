"""Chat with the bot in the terminal, without Meta (stub notifier, file printer).

Usage:
    python -m scripts.chat_cli [--channel whatsapp|messenger|instagram|cli] [--user demo1]
                               [--no-llm] [--reset] [--bridge]

Type messages as a customer would. A line starting with "/" is sent as a button payload
(e.g. /CAT:momo, /CONFIRM:yes); a bare number picks one of the options shown.
--bridge shows WhatsApp replies exactly as the web bridge sends them (numbered text menus);
it is the default for --channel whatsapp when WHATSAPP_PROVIDER=web_bridge.
Commands: :state  :cart  :quit
"""
from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import logging
import sys
import uuid
from collections.abc import Sequence
from typing import TextIO

from sqlalchemy import delete

from app.channels.whatsapp_web import render_text as bridge_text
from app.config import Settings, get_settings
from app.container import Container, build_container
from app.contracts import Channel, IncomingMessage, OutgoingMessage
from app.core.cart import Cart
from app.core.render_text import render_plain
from app.core.stubs import LoggingNotifier
from app.db import repo
from app.db.models import ConversationSession

DEFAULT_USERS = {
    Channel.WHATSAPP: "9779800000099",
    Channel.MESSENGER: "demo-psid-cli",
    Channel.INSTAGRAM: "demo-igsid-cli",
    Channel.CLI: "demo1",
}


def whatsapp_calls(messages: list[OutgoingMessage]) -> int:
    """API calls the WhatsApp adapter would make: an image with options costs 2."""
    return sum(2 if m.image_path and m.options else 1 for m in messages)


def build_cli_container(settings: Settings, *, no_llm: bool) -> Container:
    overrides: dict[str, object] = {"printer_backend": "file"}
    if no_llm:
        overrides["llm_provider"] = "none"
    s = settings.model_copy(update=overrides)
    return build_container(s, notifier=LoggingNotifier())


def reset_user(container: Container, channel: Channel, user_id: str) -> None:
    with container.session_factory() as db, db.begin():
        db.execute(delete(ConversationSession).where(
            ConversationSession.channel == str(channel),
            ConversationSession.channel_user_id == user_id))


def _show_state(container: Container, channel: Channel, user_id: str, out: TextIO) -> None:
    with container.session_factory() as db, db.begin():
        sess = repo.get_or_create_session(db, channel, user_id)
        out.write(f"state={sess.state} context={sess.context_json}\n")


def _show_cart(container: Container, channel: Channel, user_id: str, out: TextIO) -> None:
    with container.session_factory() as db, db.begin():
        sess = repo.get_or_create_session(db, channel, user_id)
        cart = Cart.from_json(sess.cart_json)
    priced = cart.price(container.menu, container.settings)
    out.write(json.dumps([{"code": p.item.code, "qty": p.qty, "line_total": p.line_total}
                          for p in priced.lines]) + f" total={priced.total}\n")


def _print_replies(replies: list[OutgoingMessage], channel: Channel, out: TextIO,
                   *, bridge: bool = False) -> None:
    for reply in replies:
        shown = bridge_text(reply) if bridge else render_plain(reply)
        if bridge and reply.image_path:
            shown = f"[image: {reply.image_path}]\n{shown}"
        out.write("bot> " + shown.replace("\n", "\n     ") + "\n")
    if replies and channel is Channel.WHATSAPP and not bridge:
        n = whatsapp_calls(replies)
        out.write(f"[would send {n} WhatsApp API call{'s' if n != 1 else ''}]\n")


async def run(container: Container, channel: Channel, user_id: str, inp: TextIO,
              out: TextIO, *, interactive: bool, bridge: bool = False) -> int:
    notifier = container.notifier
    seen = len(notifier.sent) if isinstance(notifier, LoggingNotifier) else 0
    counter = itertools.count(1)
    session_tag = uuid.uuid4().hex[:8]
    try:
        while True:
            if interactive:
                out.write("you> ")
                out.flush()
            line = inp.readline()
            if not line:
                break
            line = line.rstrip("\n").strip()
            if not line:
                continue
            if not interactive:
                out.write(f"you> {line}\n")
            if line in (":quit", ":q", ":exit"):
                break
            if line == ":state":
                _show_state(container, channel, user_id, out)
                continue
            if line == ":cart":
                _show_cart(container, channel, user_id, out)
                continue
            mid = f"cli-{session_tag}-{next(counter)}"
            if line.startswith("/"):
                msg = IncomingMessage(channel=channel, user_id=user_id, message_id=mid,
                                      kind="payload", payload=line[1:].strip(),
                                      text=line[1:].strip())
            else:
                msg = IncomingMessage(channel=channel, user_id=user_id, message_id=mid,
                                      kind="text", text=line)
            replies = await container.engine.handle(msg)
            _print_replies(replies, channel, out, bridge=bridge)
            if isinstance(notifier, LoggingNotifier) and len(notifier.sent) > seen:
                for _ch, _uid, msgs in notifier.sent[seen:]:
                    out.write("[notification]\n")
                    _print_replies(msgs, channel, out, bridge=bridge)
                seen = len(notifier.sent)
    finally:
        await container.http.aclose()
        container.engine_db.dispose()
    return 0


def main(argv: Sequence[str] | None = None, *, settings: Settings | None = None,
         inp: TextIO | None = None, out: TextIO | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.chat_cli",
                                     description="Chat with the bot in the terminal.")
    parser.add_argument("--channel", choices=[c.value for c in Channel if c is not Channel.WEB],
                        default="cli")
    parser.add_argument("--user", default=None, help="customer id (default depends on channel)")
    parser.add_argument("--no-llm", action="store_true", help="keyword NLU only, no AI model")
    parser.add_argument("--reset", action="store_true", help="start this user's chat fresh")
    parser.add_argument("--bridge", action="store_true",
                        help="show replies as the WhatsApp web bridge sends them")
    args = parser.parse_args(argv)

    inp = inp or sys.stdin
    out = out or sys.stdout
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    channel = Channel(args.channel)
    user_id = args.user or DEFAULT_USERS[channel]
    container = build_cli_container(settings or get_settings(), no_llm=args.no_llm)
    container.settings.data_dir.mkdir(parents=True, exist_ok=True)
    if args.reset:
        reset_user(container, channel, user_id)
    interactive = inp.isatty() if hasattr(inp, "isatty") else False
    if interactive:
        out.write(f"Chatting as {channel.value}:{user_id}. "
                  "Type /PAYLOAD for buttons, :state, :cart, :quit.\n")
    bridge = channel is Channel.WHATSAPP and (args.bridge
                                              or container.settings.whatsapp_web_bridge)
    return asyncio.run(run(container, channel, user_id, inp, out, interactive=interactive,
                           bridge=bridge))


if __name__ == "__main__":
    raise SystemExit(main())
