"""Notifier factory (phase 0 stub; replaced by the meta-channels workstream)."""
from __future__ import annotations

import httpx
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.contracts import Notifier
from app.core.budget import MessageBudget
from app.core.stubs import LoggingNotifier


def build_notifier(settings: Settings, http: httpx.AsyncClient,
                   session_factory: sessionmaker, budget: MessageBudget) -> Notifier:
    return LoggingNotifier()
