"""Excel log: headers, append, dedupe, monthly files, formula injection, lock files."""
from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app.kitchen import excel as excel_mod
from app.kitchen.excel import ITEMS_HEADERS, ORDERS_HEADERS, ExcelLocked, ExcelLog
from tests.kitchen.conftest import sample_order

TZ = "Asia/Kathmandu"


@pytest.fixture
def log(tmp_path: Path) -> ExcelLog:
    return ExcelLog(tmp_path / "orders", TZ)


@pytest.mark.parametrize("value,expected", [
    ("=HYPERLINK(\"http://x\")", "'=HYPERLINK(\"http://x\")"), ("+977", "'+977"),
    ("-2+3", "'-2+3"), ("@SUM(A1)", "'@SUM(A1)"), ("\t=1", "'\t=1"),
    ("Baneshwor", "Baneshwor"), (640, 640), (-5, -5), (None, None), ("", ""),
])
def test_safe_cell(value, expected) -> None:
    assert ExcelLog.safe_cell(value) == expected


def test_path_uses_kathmandu_month(log: ExcelLog) -> None:
    # 2026-12-31 19:00 UTC is already 2027-01-01 in Kathmandu
    assert log.path_for(datetime(2026, 12, 31, 19, 0, tzinfo=UTC)).name == "orders-2027-01.xlsx"
    assert log.path_for(datetime(2026, 12, 31, 18, 0, tzinfo=UTC)).name == "orders-2026-12.xlsx"


def test_append_creates_headers_rows_and_dedupes(log: ExcelLog) -> None:
    order = sample_order()
    path = log.append(order)
    log.append(order)  # same ref again: skipped
    log.append(sample_order(id=8, order_ref="CK-261219-008"))
    wb = load_workbook(path)
    ws, items = wb["Orders"], wb["Items"]
    assert [c.value for c in ws[1]] == ORDERS_HEADERS
    assert [c.value for c in items[1]] == ITEMS_HEADERS
    assert ws[1][0].font.bold and ws.freeze_panes == "A2"
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    assert [r[0] for r in rows] == ["CK-261219-007", "CK-261219-008"]
    first = dict(zip(ORDERS_HEADERS, rows[0], strict=True))
    assert first["Date"] == "2026-12-19" and first["Time"] == "11:45"
    assert first["Items"] == "2 x Chicken Steam Momo, 1 x Coke 500ml"
    assert (first["Subtotal"], first["Delivery"], first["Total"]) == (520, 100, 620)
    assert first["Payment Method"] == "eSewa" and first["Payment Status"] == "paid"
    item_rows = list(items.iter_rows(min_row=2, values_only=True))
    assert len(item_rows) == 4
    assert item_rows[0] == ("CK-261219-007", "MOMO-CHK-STEAM", "Chicken Steam Momo", 2, 220, 440)
    assert not list(path.parent.glob("*.tmp.xlsx"))


def test_append_escapes_untrusted_strings(log: ExcelLog) -> None:
    path = log.append(sample_order(customer_name="=cmd|' /C calc'!A0", address="@evil",
                                   note="+1 extra"))
    row = list(load_workbook(path)["Orders"].iter_rows(min_row=2, values_only=True))[0]
    rec = dict(zip(ORDERS_HEADERS, row, strict=True))
    assert rec["Customer"] == "'=cmd|' /C calc'!A0"
    assert rec["Address"] == "'@evil"
    assert rec["Note"] == "'+1 extra"


def test_new_month_new_file(log: ExcelLog) -> None:
    a = log.append(sample_order())
    b = log.append(sample_order(order_ref="CK-270101-001",
                                confirmed_at=datetime(2027, 1, 1, 6, 0, tzinfo=UTC)))
    assert a.name == "orders-2026-12.xlsx" and b.name == "orders-2027-01.xlsx"


@pytest.mark.parametrize("lock_name", ["~$orders-2026-12.xlsx", ".~lock.orders-2026-12.xlsx#"])
def test_lock_file_raises_excel_locked(log: ExcelLog, lock_name: str) -> None:
    log.directory.mkdir(parents=True)
    (log.directory / lock_name).write_text("owner")
    assert ExcelLog.is_locked(log.directory / "orders-2026-12.xlsx")
    with pytest.raises(ExcelLocked):
        log.append(sample_order())
    (log.directory / lock_name).unlink()
    assert log.append(sample_order()).exists()


def test_permission_error_on_replace_is_excel_locked(log: ExcelLog, monkeypatch) -> None:
    def deny(src, dst):
        raise PermissionError("file in use")

    monkeypatch.setattr(excel_mod.os, "replace", deny)
    with pytest.raises(ExcelLocked):
        log.append(sample_order())
    assert not list(log.directory.glob("*.tmp.xlsx"))
    monkeypatch.setattr(excel_mod.os, "replace", os.replace)


def test_export_month_regenerates_sorted_copy(log: ExcelLog) -> None:
    later = sample_order(id=9, order_ref="CK-261219-009",
                         confirmed_at=datetime(2026, 12, 19, 8, 0, tzinfo=UTC))
    path = log.export_month(2026, 12, [later, sample_order()])
    assert path.name == "orders-2026-12-export.xlsx"
    refs = [r[0] for r in load_workbook(path)["Orders"].iter_rows(min_row=2, values_only=True)]
    assert refs == ["CK-261219-007", "CK-261219-009"]
    # running again overwrites instead of appending
    path = log.export_month(2026, 12, [sample_order()])
    refs = [r[0] for r in load_workbook(path)["Orders"].iter_rows(min_row=2, values_only=True)]
    assert refs == ["CK-261219-007"]
    (log.directory / "~$orders-2026-12-export.xlsx").write_text("x")
    with pytest.raises(ExcelLocked):
        log.export_month(2026, 12, [])
