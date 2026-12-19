"""Print a sample kitchen ticket to check the printer setup.

    python -m scripts.test_print [--backend file|system|escpos_network|escpos_usb|none]
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TextIO

from app.config import Settings, get_settings
from app.contracts import (
    Channel,
    OrderLine,
    OrderStatus,
    OrderView,
    PaymentMethod,
    PaymentStatus,
)
from app.kitchen.printer import PRINT_LOCK, PrintError, build_printer
from app.kitchen.ticket import render_ticket, ticket_to_text

BACKENDS = ("file", "system", "escpos_network", "escpos_usb", "none")


def sample_order() -> OrderView:
    lines = (
        OrderLine("MOMO-CHK-STEAM", "Chicken Steam Momo", 220, 2, 440),
        OrderLine("DRK-COKE", "Coke 500ml", 80, 1, 80),
        OrderLine("THAK-VEG", "Veg Thakali Set", 350, 1, 350),
    )
    now = datetime.now(UTC)
    return OrderView(
        id=0, order_ref="TEST-000000-001", channel=Channel.CLI, channel_user_id="test",
        customer_name="Test Customer", phone="9800000000",
        address="Baneshwor, near Everest Bank, Kathmandu", note="less spicy, extra achar",
        lines=lines, subtotal=870, delivery_fee=100, total=970,
        payment_method=PaymentMethod.COD, payment_status=PaymentStatus.COD_DUE,
        status=OrderStatus.CONFIRMED, created_at=now, confirmed_at=now,
    )


def run(settings: Settings, out: TextIO = sys.stdout) -> int:
    ticket = render_ticket(sample_order(), kitchen_name=settings.kitchen_name,
                           columns=settings.printer_columns, tz=settings.timezone)
    out.write(ticket_to_text(ticket))
    printer = build_printer(settings)
    out.write(f"\nBackend: {settings.printer_backend}  check: {printer.check()}\n")
    try:
        with PRINT_LOCK:
            printer.print_ticket(ticket, copies=1)
    except PrintError as exc:
        out.write(f"FAILED: {exc}\n")
        return 1
    if settings.printer_backend in ("file", "system"):
        out.write(f"Ticket file written to {settings.tickets_dir}/\n")
    out.write("OK\n")
    return 0


def main(argv: Sequence[str] | None = None, *, settings: Settings | None = None,
         out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backend", choices=BACKENDS, help="override PRINTER_BACKEND")
    args = parser.parse_args(argv)
    settings = settings or get_settings()
    if args.backend:
        settings = settings.model_copy(update={"printer_backend": args.backend})
    return run(settings, out)


if __name__ == "__main__":
    raise SystemExit(main())
