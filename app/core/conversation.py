"""Conversation engine: per-customer state machine (phase 0 skeleton)."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.contracts import NLU, IncomingMessage, OutgoingMessage, PaymentService
from app.core.budget import MessageBudget
from app.core.clock import utcnow
from app.core.menu import Menu
from app.core.orders import OrderService


class ConversationEngine:
    def __init__(self, *, settings: Settings, session_factory: sessionmaker, menu: Menu,
                 nlu: NLU, payments: PaymentService, orders: OrderService,
                 budget: MessageBudget, clock: Callable[[], datetime] = utcnow) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.menu = menu
        self.nlu = nlu
        self.payments = payments
        self.orders = orders
        self.budget = budget
        self.clock = clock

    async def handle(self, msg: IncomingMessage) -> list[OutgoingMessage]:
        return [OutgoingMessage(text=f"Namaste from {self.settings.kitchen_name}! "
                                     "Ordering opens soon.")]

    def reload_menu(self, menu: Menu) -> None:
        self.menu = menu
