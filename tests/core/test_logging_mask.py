"""Phone numbers are masked in log records."""
from __future__ import annotations

import logging

import pytest

from app.logging_setup import PhoneMaskFilter


@pytest.mark.parametrize("raw, masked", [
    ("call 9812345678 now", "call 98******78 now"),
    ("call 9712345678 now", "call 97******78 now"),
    ("call 9612345678 now", "call 96******78 now"),
    ("wa_id 9779612345678", "wa_id 96******78"),
    ("order 12345678901234", "order 12345678901234"),
])
def test_phone_numbers_are_masked(raw: str, masked: str) -> None:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "%s", (raw,), None)
    PhoneMaskFilter().filter(record)
    assert record.getMessage() == masked
