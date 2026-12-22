"""FastAPI application factory, lifespan and the periodic background loop."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.container import Container, build_container
from app.db import repo
from app.logging_setup import setup_logging
from app.web import (
    bridge_routes,
    errors,
    health,
    kitchen_routes,
    order_routes,
    payment_routes,
    public_routes,
    store_routes,
    webhooks,
)
from app.web.middleware import TunnelGuardMiddleware

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
PERIODIC_SECONDS = 60


def _prepare(container: Container) -> None:
    s = container.settings
    for d in (s.data_dir, Path(s.excel_dir), Path(s.tickets_dir)):
        d.mkdir(parents=True, exist_ok=True)
    if s.app_env == "prod":
        problems = s.validate_for_prod()
        if problems:
            raise RuntimeError("Refusing to start in prod: " + "; ".join(problems))
    if not s.kitchen_password:
        s.kitchen_password = secrets.token_urlsafe(12)
        # dev only (prod refuses to start without one): shown on the console, never in the log file
        print(f"Kitchen password not set; generated for this run: {s.kitchen_password}",
              file=sys.stderr)
        log.warning("Kitchen password not set; a random one was generated for this run")
    log.info(
        "chulo %s env=%s menu=%s channels: messenger=%s instagram=%s whatsapp=%s (%s) "
        "llm=%s printer=%s payments=%s",
        __version__, s.app_env, container.menu.version, s.messenger_enabled,
        s.instagram_enabled, s.whatsapp_enabled, s.whatsapp_provider, s.llm_provider,
        s.printer_backend,
        ",".join(m.value for m in container.payments.available_methods()),
    )


async def run_periodic_once(container: Container, *, purge: bool = False) -> None:
    """One pass of the periodic jobs; every job isolated."""
    try:
        await container.payments.reconcile()
    except Exception:
        log.exception("payments.reconcile failed")
    try:
        await container.orders.retry_pending_excel()
    except Exception:
        log.exception("orders.retry_pending_excel failed")
    if purge:
        try:
            with container.session_factory() as db, db.begin():
                n = repo.purge_processed(db)
            log.info("purged %d processed message ids", n)
        except Exception:
            log.exception("purge_processed failed")


async def _periodic_loop(container: Container) -> None:
    last_purge_day = None
    while True:
        await asyncio.sleep(PERIODIC_SECONDS)
        today = datetime.now(UTC).date()
        await run_periodic_once(container, purge=today != last_purge_day)
        last_purge_day = today


def create_app(container: Container | None = None) -> FastAPI:
    provided = container

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        c = provided
        if c is None:
            from app.config import get_settings

            settings = get_settings()
            setup_logging(settings.log_level, settings.log_dir)
            c = build_container(settings)
        app.state.container = c
        _prepare(c)
        task = asyncio.create_task(_periodic_loop(c))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            if provided is None:
                await c.http.aclose()

    app = FastAPI(title="Chulo", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    if container is not None:
        app.state.container = container
    app.add_middleware(TunnelGuardMiddleware)
    errors.install(app)
    app.include_router(health.router)
    app.include_router(webhooks.router)
    app.include_router(bridge_routes.router)
    app.include_router(payment_routes.router)
    app.include_router(kitchen_routes.router)
    app.include_router(public_routes.router)
    app.include_router(store_routes.router)
    app.include_router(order_routes.router)
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return app


app = create_app()
