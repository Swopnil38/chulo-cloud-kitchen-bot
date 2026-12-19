"""Per-user asyncio locks shared by the webhook handler and payment events."""
from __future__ import annotations

import asyncio
import weakref

from app.contracts import Channel

_LOCKS: weakref.WeakValueDictionary[tuple[str, str], asyncio.Lock] = (
    weakref.WeakValueDictionary()
)


def user_lock(channel: Channel, user_id: str) -> asyncio.Lock:
    """Return the lock for (channel, user_id); the same key gives the same lock while referenced."""
    key = (str(channel), str(user_id))
    lock = _LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _LOCKS[key] = lock
    return lock
