"""KitchenSink: Excel + print isolation, reprint, Excel retry, and the OrderService wiring."""
from __future__ import annotations

from pathlib import Path

from app.contracts import PaymentMethod
from app.core.cart import Cart
from app.kitchen.excel import ExcelLog
from app.kitchen.printer import FilePrinter, NullPrinter, Printer, PrintError
from app.kitchen.sink import KitchenSink, build_order_sink
from tests.kitchen.conftest import sample_order


class FailingPrinter(Printer):
    name = "failing"

    def print_ticket(self, ticket, copies=1):
        raise PrintError("paper out")


def _sink(settings, printer=None) -> KitchenSink:
    return KitchenSink(settings, ExcelLog(Path(settings.excel_dir), settings.timezone),
                       printer or FilePrinter(settings.tickets_dir))


async def test_confirmed_order_written_and_printed(settings) -> None:
    sink = _sink(settings)
    result = await sink.on_order_confirmed(sample_order())
    assert result.excel_ok and result.printed and result.print_error is None
    assert (Path(settings.excel_dir) / "orders-2026-12.xlsx").exists()
    assert [p.name for p in Path(settings.tickets_dir).iterdir()] == ["CK-261219-007-1.txt"]


async def test_print_failure_does_not_block_excel(settings) -> None:
    result = await _sink(settings, FailingPrinter()).on_order_confirmed(sample_order())
    assert result.excel_ok is True
    assert result.printed is False and result.print_error == "paper out"


async def test_excel_locked_does_not_block_print_and_retry_works(settings) -> None:
    sink = _sink(settings)
    d = Path(settings.excel_dir)
    d.mkdir(parents=True)
    (d / "~$orders-2026-12.xlsx").write_text("x")
    result = await sink.on_order_confirmed(sample_order())
    assert result.excel_ok is False and "open" in (result.excel_error or "")
    assert result.printed is True
    assert await sink.retry_excel(sample_order()) is False
    (d / "~$orders-2026-12.xlsx").unlink()
    assert await sink.retry_excel(sample_order()) is True


async def test_reprint_marks_ticket_and_null_printer(settings) -> None:
    sink = _sink(settings)
    result = await sink.reprint(sample_order())
    assert result.printed
    text = next(Path(settings.tickets_dir).iterdir()).read_text(encoding="utf-8")
    assert "REPRINT" in text
    off = await _sink(settings, NullPrinter()).reprint(sample_order())
    assert off.printed is False and off.print_error is None


async def test_copies_setting_is_passed(settings) -> None:
    seen = []

    class Recording(Printer):
        name = "rec"

        def print_ticket(self, ticket, copies=1):
            seen.append(copies)

    s = settings.model_copy(update={"print_copies": 2})
    await _sink(s, Recording()).on_order_confirmed(sample_order())
    assert seen == [2]


def test_build_order_sink(settings) -> None:
    sink = build_order_sink(settings)
    assert isinstance(sink, KitchenSink)
    assert isinstance(sink.printer, FilePrinter)


async def test_order_service_end_to_end_with_real_sink(make_container, settings) -> None:
    c = make_container(sink=build_order_sink(settings))
    cart = Cart()
    cart.add("MOMO-CHK-STEAM", 2)
    order = c.orders.create_order(channel=sample_order().channel, user_id="9779800000001",
                                  cart=cart, name="Sita Sharma", phone="9800000001",
                                  address="=1+1 Baneshwor", note=None,
                                  method=PaymentMethod.COD)
    view = await c.orders.confirm_cod(order.id)
    assert view.excel_written and view.print_count == 1 and view.print_error is None
    files = list(Path(settings.tickets_dir).iterdir())
    assert len(files) == 1
    from openpyxl import load_workbook

    xlsx = next(Path(settings.excel_dir).glob("orders-*.xlsx"))
    row = list(load_workbook(xlsx)["Orders"].iter_rows(min_row=2, values_only=True))[0]
    assert row[6] == "'=1+1 Baneshwor"
