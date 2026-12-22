"""Dependency container: builds and wires every service once per process."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx
from fastapi.templating import Jinja2Templates
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.ai.nlu import build_nlu
from app.channels.registry import build_notifier
from app.config import Settings, get_settings
from app.contracts import NLU, Notifier, OrderSink, PaymentService
from app.core import messages
from app.core.accounts import AccountService
from app.core.budget import MessageBudget
from app.core.conversation import ConversationEngine
from app.core.menu import Menu
from app.core.orders import OrderService
from app.core.store import StoreService
from app.db.base import init_db, make_engine, make_session_factory
from app.kitchen.sink import build_order_sink
from app.payments.service import build_payment_service

TEMPLATES_DIR = Path(__file__).parent / "templates"


@dataclass
class Container:
    settings: Settings
    http: httpx.AsyncClient
    engine_db: Engine
    session_factory: sessionmaker[Session]
    menu: Menu
    faq_text: str
    budget: MessageBudget
    notifier: Notifier
    sink: OrderSink
    orders: OrderService
    payments: PaymentService
    nlu: NLU
    engine: ConversationEngine
    templates: Jinja2Templates
    store: StoreService | None = None
    accounts: AccountService | None = None

    def reload_menu(self, menu: Menu) -> None:
        """The only way to swap the menu at runtime."""
        self.menu = menu
        self.engine.reload_menu(menu)
        self.orders.reload_menu(menu)
        self.nlu.reload_menu(menu)
        if self.store is not None:
            self.store.reload_offers()


def _read_faq(path: str) -> str:
    p = Path(path)
    return p.read_text(encoding="utf-8") if p.exists() else ""


def build_container(settings: Settings | None = None, *,
                    notifier: Notifier | None = None,
                    sink: OrderSink | None = None,
                    nlu: NLU | None = None,
                    payments_factory: Callable[[OrderService], PaymentService] | None = None,
                    http: httpx.AsyncClient | None = None) -> Container:
    settings = settings or get_settings()
    http = http or httpx.AsyncClient(timeout=10.0)
    engine_db = make_engine(settings.database_url)
    init_db(engine_db)
    session_factory = make_session_factory(engine_db)
    menu = Menu.load(settings.menu_file)
    messages.install(messages.Messages.load(settings.messages_file))
    faq_text = _read_faq(settings.faq_file)
    budget = MessageBudget(session_factory, settings)
    notifier = notifier or build_notifier(settings, http, session_factory, budget)
    sink = sink or build_order_sink(settings)
    orders = OrderService(settings=settings, session_factory=session_factory, menu=menu,
                          sink=sink, notifier=notifier)
    if payments_factory is not None:
        payments = payments_factory(orders)
    else:
        payments = build_payment_service(settings, http, orders, session_factory)
    orders.methods_provider = payments.available_methods
    nlu = nlu or build_nlu(settings, http, menu, faq_text)
    engine = ConversationEngine(settings=settings, session_factory=session_factory, menu=menu,
                                nlu=nlu, payments=payments, orders=orders, budget=budget)
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    store = StoreService(settings=settings, orders=orders, payments=payments,
                         notifier=notifier)
    return Container(settings=settings, http=http, engine_db=engine_db,
                     session_factory=session_factory, menu=menu, faq_text=faq_text,
                     budget=budget, notifier=notifier, sink=sink, orders=orders,
                     payments=payments, nlu=nlu, engine=engine, templates=templates,
                     store=store,
                     accounts=AccountService(settings=settings,
                                             session_factory=session_factory))
