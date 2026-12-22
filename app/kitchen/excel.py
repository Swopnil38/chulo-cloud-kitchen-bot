"""Monthly Excel order log (append-only) and on-demand export copies."""
from __future__ import annotations

import contextlib
import os
import threading
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.worksheet.worksheet import Worksheet

from app.contracts import OrderView
from app.core.clock import to_local
from app.kitchen.ticket import METHOD_LABEL, RIDER_LIQUOR_NOTE

ORDERS_HEADERS = ["Order Ref", "Date", "Time", "Channel", "Customer", "Phone", "Address", "Items",
                  "Subtotal", "Delivery", "Total", "Payment Method", "Payment Status", "Status",
                  "Note", "Age Check", "Discount", "Offer", "Deliver At"]
ITEMS_HEADERS = ["Order Ref", "Item Code", "Item", "Qty", "Unit Price", "Line Total"]
_WIDTHS = {"Order Ref": 16, "Date": 11, "Time": 7, "Customer": 20, "Phone": 12, "Address": 36,
           "Items": 44, "Note": 24, "Item": 24, "Item Code": 16, "Payment Method": 16,
           "Payment Status": 14, "Offer": 30, "Deliver At": 16}

_EXCEL_LOCK = threading.Lock()   # process-wide: one writer at a time
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class ExcelLocked(RuntimeError):
    """The monthly file is open in Excel/LibreOffice (or not writable); retry later."""


def _items_text(order: OrderView) -> str:
    return ", ".join(f"{ln.qty} x {ln.name}" for ln in order.lines)


class ExcelLog:
    def __init__(self, directory: Path | str, tz: str) -> None:
        self.directory = Path(directory)
        self.tz = tz

    # ------------------------------------------------------------------ helpers

    def path_for(self, when: datetime) -> Path:
        local = to_local(when, self.tz)
        return self.directory / f"orders-{local:%Y-%m}.xlsx"

    def export_path(self, year: int, month: int) -> Path:
        return self.directory / f"orders-{year:04d}-{month:02d}-export.xlsx"

    @staticmethod
    def is_locked(path: Path) -> bool:
        """Office lock files next to the workbook mean someone has it open."""
        path = Path(path)
        return ((path.parent / f"~${path.name}").exists()
                or (path.parent / f".~lock.{path.name}#").exists())

    @staticmethod
    def safe_cell(value: object) -> object:
        """Neutralise formula injection: strings starting with = + - @ get a leading '."""
        if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
            return "'" + value
        return value

    def _row(self, order: OrderView) -> list[object]:
        when = to_local(order.confirmed_at or order.created_at, self.tz)
        values: list[object] = [
            order.order_ref, when.strftime("%Y-%m-%d"), when.strftime("%H:%M"),
            order.channel.value, order.customer_name, order.phone, order.address,
            _items_text(order), order.subtotal, order.delivery_fee, order.total,
            METHOD_LABEL[order.payment_method], order.payment_status.value,
            order.status.value, order.note or "",
            RIDER_LIQUOR_NOTE if order.age_check else "",
            order.discount, order.offer_note or "",
            to_local(order.deliver_at, self.tz).strftime("%Y-%m-%d %H:%M")
            if order.deliver_at else "",
        ]
        return [self.safe_cell(v) for v in values]

    def _item_rows(self, order: OrderView) -> list[list[object]]:
        return [[self.safe_cell(v) for v in (order.order_ref, ln.item_code, ln.name, ln.qty,
                                              ln.unit_price, ln.line_total)]
                for ln in order.lines]

    @staticmethod
    def _header(ws: Worksheet, headers: list[str]) -> None:
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        ws.freeze_panes = "A2"
        for i, name in enumerate(headers, start=1):
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = \
                _WIDTHS.get(name, 10)

    def _new_workbook(self) -> Workbook:
        wb = Workbook()
        ws = wb.active
        ws.title = "Orders"
        self._header(ws, ORDERS_HEADERS)
        self._header(wb.create_sheet("Items"), ITEMS_HEADERS)
        return wb

    def _save_atomic(self, wb: Workbook, path: Path) -> None:
        tmp = path.with_name(path.stem + ".tmp.xlsx")
        try:
            wb.save(tmp)
            os.replace(tmp, path)
        except PermissionError as exc:  # Windows: file open in Excel
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise ExcelLocked(f"{path.name} is open or not writable: {exc}") from exc

    # ------------------------------------------------------------------ public

    def append(self, order: OrderView) -> Path:
        """Append one order (Orders + Items rows). Skips refs already present."""
        path = self.path_for(order.confirmed_at or order.created_at)
        with _EXCEL_LOCK:
            self.directory.mkdir(parents=True, exist_ok=True)
            if self.is_locked(path):
                raise ExcelLocked(f"{path.name} is open in a spreadsheet program")
            if path.exists():
                try:
                    wb = load_workbook(path)
                except PermissionError as exc:
                    raise ExcelLocked(f"{path.name} cannot be read: {exc}") from exc
                orders_ws = wb["Orders"] if "Orders" in wb.sheetnames else None
                if orders_ws is None:
                    orders_ws = wb.create_sheet("Orders", 0)
                    self._header(orders_ws, ORDERS_HEADERS)
                elif orders_ws.max_column < len(ORDERS_HEADERS):
                    # a file started by an older version: name the new trailing columns
                    for i in range(orders_ws.max_column + 1, len(ORDERS_HEADERS) + 1):
                        cell = orders_ws.cell(row=1, column=i, value=ORDERS_HEADERS[i - 1])
                        cell.font = Font(bold=True)
                if "Items" not in wb.sheetnames:
                    self._header(wb.create_sheet("Items"), ITEMS_HEADERS)
                existing = {row[0] for row in orders_ws.iter_rows(min_row=2, max_col=1,
                                                                   values_only=True)}
                if order.order_ref in existing:
                    return path
            else:
                wb = self._new_workbook()
            wb["Orders"].append(self._row(order))
            for row in self._item_rows(order):
                wb["Items"].append(row)
            self._save_atomic(wb, path)
        return path

    def export_month(self, year: int, month: int, orders: Iterable[OrderView]) -> Path:
        """Regenerate the month from the DB into orders-YYYY-MM-export.xlsx (safe to open)."""
        path = self.export_path(year, month)
        wb = self._new_workbook()
        for order in sorted(orders, key=lambda o: (o.confirmed_at or o.created_at, o.id)):
            wb["Orders"].append(self._row(order))
            for row in self._item_rows(order):
                wb["Items"].append(row)
        with _EXCEL_LOCK:
            self.directory.mkdir(parents=True, exist_ok=True)
            if self.is_locked(path):
                raise ExcelLocked(f"{path.name} is open; close it and export again")
            self._save_atomic(wb, path)
        return path
