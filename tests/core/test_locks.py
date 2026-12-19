"""Per-user asyncio locks."""
from __future__ import annotations

import asyncio

from app.contracts import Channel
from app.core.locks import user_lock


def test_same_key_same_lock() -> None:
    a = user_lock(Channel.WHATSAPP, "u1")
    assert user_lock(Channel.WHATSAPP, "u1") is a
    assert user_lock(Channel.MESSENGER, "u1") is not a
    assert user_lock(Channel.WHATSAPP, "u2") is not a


async def test_lock_serialises_same_user() -> None:
    events: list[str] = []

    async def work(tag: str) -> None:
        async with user_lock(Channel.CLI, "same"):
            events.append(f"start-{tag}")
            await asyncio.sleep(0.01)
            events.append(f"end-{tag}")

    await asyncio.gather(work("a"), work("b"))
    assert events in (["start-a", "end-a", "start-b", "end-b"],
                      ["start-b", "end-b", "start-a", "end-a"])
