"""NLU factory (phase 0 stub; replaced by the meta-channels workstream)."""
from __future__ import annotations

import httpx

from app.config import Settings
from app.contracts import NLU
from app.core.menu import Menu
from app.core.stubs import StaticNLU


def build_nlu(settings: Settings, http: httpx.AsyncClient, menu: Menu, faq_text: str) -> NLU:
    return StaticNLU()
