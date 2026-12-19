"""Printers: file output, OS print command, ESC/POS text, factory."""
from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import pytest

from app.kitchen import printer as printer_mod
from app.kitchen.printer import (
    EscposNetworkPrinter,
    EscposUsbPrinter,
    FilePrinter,
    NullPrinter,
    PrintError,
    SystemPrinter,
    build_printer,
    to_escpos_text,
)
from app.kitchen.ticket import render_ticket, ticket_to_text
from tests.kitchen.conftest import sample_order


def _ticket(**kw):
    return render_ticket(sample_order(**kw), kitchen_name="K", columns=48, tz="Asia/Kathmandu")


def test_to_escpos_text_is_ascii_only() -> None:
    out = to_escpos_text("सीता momo – Rs 220 ✓")
    assert out.isascii()
    assert out.startswith("???? momo ? Rs 220 ?")


def test_file_printer_writes_numbered_files(tmp_path: Path) -> None:
    p = FilePrinter(tmp_path / "tickets")
    t = _ticket()
    p.print_ticket(t)
    p.print_ticket(t)
    files = sorted(x.name for x in (tmp_path / "tickets").iterdir())
    assert files == ["CK-261219-007-1.txt", "CK-261219-007-2.txt"]
    assert (tmp_path / "tickets" / files[0]).read_text(encoding="utf-8") == ticket_to_text(t)
    assert p.check() == "ok"


def test_file_printer_sanitises_ref(tmp_path: Path) -> None:
    p = FilePrinter(tmp_path)
    p.print_ticket(_ticket(order_ref="../../etc/x"))
    assert [x.name for x in tmp_path.iterdir()] == ["______etc_x-1.txt"]


def test_file_printer_error_is_print_error(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(PrintError):
        FilePrinter(blocker / "sub").print_ticket(_ticket())


def test_system_printer_lp_command(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(printer_mod.shutil, "which",
                        lambda name: "/usr/bin/lp" if name == "lp" else None)
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "request id is X", "")

    monkeypatch.setattr(printer_mod.subprocess, "run", fake_run)
    p = SystemPrinter(tmp_path, "Kitchen_80mm", platform="linux")
    p.print_ticket(_ticket(), copies=2)
    path = str(tmp_path / "CK-261219-007-1.txt")
    assert calls == [["/usr/bin/lp", "-n", "2", "-d", "Kitchen_80mm", path]]


def test_system_printer_lpr_fallback_and_failure(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(printer_mod.shutil, "which",
                        lambda name: "/usr/bin/lpr" if name == "lpr" else None)
    monkeypatch.setattr(printer_mod.subprocess, "run", lambda cmd, **kw:
                        subprocess.CompletedProcess(cmd, 1, "", "lpr: printer offline"))
    p = SystemPrinter(tmp_path, "", platform="darwin")
    assert p.command(tmp_path / "a.txt", 1) == ["/usr/bin/lpr", "-#1", str(tmp_path / "a.txt")]
    with pytest.raises(PrintError, match="printer offline"):
        p.print_ticket(_ticket())


def test_system_printer_without_cups(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(printer_mod.shutil, "which", lambda name: None)
    p = SystemPrinter(tmp_path, platform="linux")
    assert "lp" in p.check()
    with pytest.raises(PrintError):
        p.print_ticket(_ticket())


def test_system_printer_windows_best_effort(tmp_path: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(printer_mod.os, "startfile", lambda path, op: calls.append((path, op)),
                        raising=False)
    p = SystemPrinter(tmp_path, platform="win32")
    p.print_ticket(_ticket(), copies=2)
    assert calls == [(str(tmp_path / "CK-261219-007-1.txt"), "print")] * 2
    assert "best-effort" in p.check()


class FakeEscpos:
    def __init__(self) -> None:
        self.ops: list[tuple] = []

    def set(self, **kw):
        self.ops.append(("set", kw))

    def text(self, t):
        self.ops.append(("text", t))

    def cut(self):
        self.ops.append(("cut",))

    def close(self):
        self.ops.append(("close",))


def test_escpos_network_prints_ascii_and_cuts(monkeypatch) -> None:
    fake = FakeEscpos()
    p = EscposNetworkPrinter("192.168.1.50", 9100)
    monkeypatch.setattr(p, "_connect", lambda: fake)
    p.print_ticket(_ticket(customer_name="सीता"), copies=2)
    texts = [op[1] for op in fake.ops if op[0] == "text"]
    assert all(t.isascii() for t in texts)
    assert sum(1 for op in fake.ops if op[0] == "cut") == 2
    assert fake.ops[-1] == ("close",)
    big = [op[1] for op in fake.ops if op[0] == "set" and op[1].get("double_height")]
    assert big and big[0]["bold"] is True


def test_escpos_errors_become_print_error(monkeypatch) -> None:
    p = EscposNetworkPrinter("", 9100)
    with pytest.raises(PrintError, match="PRINTER_HOST"):
        p.print_ticket(_ticket())
    p = EscposNetworkPrinter("10.0.0.9", 9100)

    def boom():
        raise OSError("connection refused")

    monkeypatch.setattr(p, "_connect", boom)
    with pytest.raises(PrintError, match="not reachable"):
        p.print_ticket(_ticket())

    class Broken(FakeEscpos):
        def text(self, t):
            raise OSError("paper out")

    monkeypatch.setattr(p, "_connect", lambda: Broken())
    with pytest.raises(PrintError, match="paper out"):
        p.print_ticket(_ticket())


def test_escpos_usb_ids_validated() -> None:
    assert "hex" in EscposUsbPrinter("zz", "0x5011").check()
    with pytest.raises(PrintError):
        EscposUsbPrinter("", "").print_ticket(_ticket())


def test_network_check(monkeypatch) -> None:
    assert EscposNetworkPrinter("", 9100).check() == "PRINTER_HOST is not set"

    def refuse(addr, timeout):
        raise ConnectionRefusedError("refused")

    monkeypatch.setattr("socket.create_connection", refuse)
    assert "not reachable" in EscposNetworkPrinter("10.0.0.9", 9100).check()


def test_build_printer(settings) -> None:
    assert isinstance(build_printer(settings), FilePrinter)
    for backend, cls in [("system", SystemPrinter), ("none", NullPrinter),
                         ("escpos_network", EscposNetworkPrinter),
                         ("escpos_usb", EscposUsbPrinter)]:
        assert isinstance(build_printer(settings.model_copy(
            update={"printer_backend": backend})), cls)
    NullPrinter().print_ticket(_ticket())


def test_print_lock_is_a_lock() -> None:
    assert isinstance(printer_mod.PRINT_LOCK, type(threading.Lock()))
