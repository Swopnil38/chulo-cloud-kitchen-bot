"""Input parsing and validation."""
from __future__ import annotations

import pytest

from app.core.validators import (
    clean_address,
    clean_name,
    clean_note,
    mask_phone,
    normalize_np_phone,
    parse_option_index,
    parse_quantity,
    phone_from_wa_id,
)


@pytest.mark.parametrize("raw, expected", [
    ("9800000001", "9800000001"),
    ("98 0000 0001", "9800000001"),
    ("980-000-0001", "9800000001"),
    ("+9779800000001", "9800000001"),
    ("+977 980-0000001", "9800000001"),
    ("9779800000001", "9800000001"),
    ("009779800000001", "9800000001"),
    ("09800000001", "9800000001"),
    ("9700000001", "9700000001"),
    ("९८००००००० १", "9800000001"),
    ("9600000001", "9600000001"),
    ("+9779612345678", "9612345678"),
    ("9779612345678", "9612345678"),
    ("9500000001", None),
    ("9900000001", None),
    ("980000000", None),
    ("98000000011", None),
    ("01-4412345", None),
    ("abc", None),
    ("", None),
])
def test_normalize_np_phone(raw: str, expected: str | None) -> None:
    assert normalize_np_phone(raw) == expected


def test_phone_from_wa_id() -> None:
    assert phone_from_wa_id("9779800000001") == "9800000001"
    assert phone_from_wa_id("9779612345678") == "9612345678"
    assert phone_from_wa_id("919800000001") is None
    assert phone_from_wa_id("") is None


@pytest.mark.parametrize("raw, expected", [
    ("sita sharma", "Sita Sharma"),
    ("  ram   bahadur  thapa ", "Ram Bahadur Thapa"),
    ("D'Souza", "D'Souza"),
    ("hari K.C.", "Hari K.C"),
    ("सीता", "सीता"),
    ("S", None),
    ("x" * 61, None),
    ("2 chicken momo", None),
    ("sita@example", None),
    ("--", None),
])
def test_clean_name(raw: str, expected: str | None) -> None:
    assert clean_name(raw) == expected


def test_clean_address() -> None:
    assert clean_address("Baneshwor, near Everest Bank") == "Baneshwor, near Everest Bank"
    assert clean_address("Baneshwor\nnear\x00 Everest Bank") == "Baneshwor, near Everest Bank"
    assert clean_address("short") is None
    assert clean_address("........,,,,,,,") is None
    assert clean_address("x" * 301) is None
    assert clean_address("") is None


@pytest.mark.parametrize("raw, expected", [
    ("2", 2), (" 3 ", 3), ("two", 2), ("dui", 2), ("tin", 3), ("ek", 1), ("2 plate", 2),
    ("x2", 2), ("2x", 2), ("2 pcs", 2), ("das", 10), ("20", 20), ("२", 2), ("3!", 3),
    ("0", None), ("21", None), ("a", None), ("many", None), ("2 chicken momo", None), ("", None),
])
def test_parse_quantity(raw: str, expected: int | None) -> None:
    assert parse_quantity(raw) == expected


def test_parse_option_index() -> None:
    assert parse_option_index("1", 3) == 0
    assert parse_option_index("3.", 3) == 2
    assert parse_option_index("4", 3) is None
    assert parse_option_index("0", 3) is None
    assert parse_option_index("11", 12) is None
    assert parse_option_index("10", 12) == 9
    assert parse_option_index("one", 3) is None
    assert parse_option_index("1", 0) is None


def test_mask_phone() -> None:
    assert mask_phone("9812345612") == "98******12"
    assert mask_phone("123") == "***"
    assert mask_phone("") == ""


def test_clean_note() -> None:
    assert clean_note("  less \x07 spicy ") == "less spicy"
    assert clean_note("x" * 300) == "x" * 200
    assert clean_note("   ") is None
