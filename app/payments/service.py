"""Payment service factory (phase 0 stub; replaced by the payments-kitchen workstream)."""
from __future__ import annotations

import httpx
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.contracts import PaymentService
from app.core.orders import OrderService
from app.core.stubs import CodOnlyPaymentService


def build_payment_service(settings: Settings, http: httpx.AsyncClient,
                          orders: OrderService, session_factory: sessionmaker) -> PaymentService:
    return CodOnlyPaymentService(orders)
