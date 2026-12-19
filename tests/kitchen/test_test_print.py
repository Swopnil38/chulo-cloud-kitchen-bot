"""scripts.test_print: sample ticket through the configured backend."""
from __future__ import annotations

import io
from pathlib import Path

from scripts import test_print


def test_file_backend_writes_ticket(settings) -> None:
    out = io.StringIO()
    assert test_print.main([], settings=settings, out=out) == 0
    text = out.getvalue()
    assert "TEST-000000-001" in text and "OK" in text
    assert [p.name for p in Path(settings.tickets_dir).iterdir()] == ["TEST-000000-001-1.txt"]


def test_backend_override_and_failure(settings) -> None:
    out = io.StringIO()
    assert test_print.main(["--backend", "none"], settings=settings, out=out) == 0
    assert "printing disabled" in out.getvalue()
    out = io.StringIO()
    rc = test_print.main(["--backend", "escpos_network"],
                         settings=settings.model_copy(update={"printer_host": ""}), out=out)
    assert rc == 1 and "FAILED" in out.getvalue()
