"""Kitchen sink: on confirmation append the order to Excel and print a ticket."""
from __future__ import annotations

import logging
from pathlib import Path

import anyio

from app.config import Settings
from app.contracts import OrderSink, OrderView, SinkResult
from app.kitchen.excel import ExcelLocked, ExcelLog
from app.kitchen.printer import PRINT_LOCK, NullPrinter, Printer, build_printer
from app.kitchen.ticket import Ticket, render_ticket

log = logging.getLogger(__name__)


class KitchenSink:
    """Implements OrderSink. Excel and printing fail independently and never raise."""

    def __init__(self, settings: Settings, excel: ExcelLog, printer: Printer) -> None:
        self.settings = settings
        self.excel = excel
        self.printer = printer

    def _ticket(self, order: OrderView, reprint: bool = False) -> Ticket:
        return render_ticket(order, kitchen_name=self.settings.kitchen_name,
                             columns=self.settings.printer_columns, tz=self.settings.timezone,
                             reprint=reprint)

    def _print_locked(self, ticket: Ticket) -> None:
        with PRINT_LOCK:
            self.printer.print_ticket(ticket, copies=max(1, self.settings.print_copies))

    async def _write_excel(self, order: OrderView) -> tuple[bool, str | None]:
        try:
            await anyio.to_thread.run_sync(self.excel.append, order)
            return True, None
        except ExcelLocked as exc:
            log.warning("excel locked for %s (will retry): %s", order.order_ref, exc)
            return False, str(exc)
        except Exception as exc:
            log.exception("excel write failed for %s", order.order_ref)
            return False, f"{exc.__class__.__name__}: {exc}"

    async def _print(self, order: OrderView, reprint: bool) -> tuple[bool, str | None]:
        if isinstance(self.printer, NullPrinter):
            return False, None
        try:
            ticket = self._ticket(order, reprint=reprint)
            await anyio.to_thread.run_sync(self._print_locked, ticket)
            return True, None
        except Exception as exc:
            log.error("print failed for %s: %s", order.order_ref, exc)
            return False, str(exc)[:300] or exc.__class__.__name__

    async def on_order_confirmed(self, order: OrderView) -> SinkResult:
        excel_ok, excel_error = await self._write_excel(order)
        printed, print_error = await self._print(order, reprint=False)
        return SinkResult(excel_ok=excel_ok, printed=printed, print_error=print_error,
                          excel_error=excel_error)

    async def reprint(self, order: OrderView) -> SinkResult:
        printed, print_error = await self._print(order, reprint=True)
        return SinkResult(excel_ok=True, printed=printed, print_error=print_error)

    async def retry_excel(self, order: OrderView) -> bool:
        ok, _ = await self._write_excel(order)
        return ok


def build_order_sink(settings: Settings) -> OrderSink:
    return KitchenSink(settings, ExcelLog(Path(settings.excel_dir), settings.timezone),
                       build_printer(settings))
