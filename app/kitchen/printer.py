"""Ticket printers: ESC/POS (LAN/USB), the OS print queue, a plain file, or disabled."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, ClassVar

from app.config import Settings
from app.kitchen.ticket import Ticket, ticket_to_text

log = logging.getLogger(__name__)

PRINT_LOCK = threading.Lock()   # printer-wide: KitchenSink holds it around every print_ticket call


class PrintError(RuntimeError):
    pass


def to_escpos_text(text: str) -> str:
    """Every non-ASCII character -> "?" (cheap printers have no Devanagari code page)."""
    return "".join(ch if ord(ch) < 128 else "?" for ch in text)


def _safe_ref(ref: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in ref)[:40] or "ticket"


class Printer(ABC):
    name: ClassVar[str]

    @abstractmethod
    def print_ticket(self, ticket: Ticket, copies: int = 1) -> None: ...   # sync, raises PrintError

    def check(self) -> str:
        """"ok" or a short problem text, for the kitchen header."""
        return "ok"


class _TicketFiles:
    """Writes data/tickets/<ref>-<n>.txt (n counts up per order)."""

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)

    def write(self, ticket: Ticket) -> Path:
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            base = _safe_ref(ticket.order_ref)
            n = 1
            while (self.directory / f"{base}-{n}.txt").exists():
                n += 1
            path = self.directory / f"{base}-{n}.txt"
            path.write_text(ticket_to_text(ticket), encoding="utf-8")
            return path
        except OSError as exc:
            raise PrintError(f"cannot write ticket file: {exc}") from exc

    def check(self) -> str:
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return f"tickets folder not writable: {exc}"
        return "ok" if os.access(self.directory, os.W_OK) else "tickets folder not writable"


class FilePrinter(Printer):
    name = "file"

    def __init__(self, directory: Path | str) -> None:
        self.files = _TicketFiles(Path(directory))

    def print_ticket(self, ticket: Ticket, copies: int = 1) -> None:
        self.files.write(ticket)

    def check(self) -> str:
        return self.files.check()


class NullPrinter(Printer):
    name = "none"

    def print_ticket(self, ticket: Ticket, copies: int = 1) -> None:
        return None

    def check(self) -> str:
        return "printing disabled"


class SystemPrinter(Printer):
    """Writes the ticket file, then hands it to the OS print queue."""

    name = "system"

    def __init__(self, directory: Path | str, printer_name: str = "",
                 platform: str | None = None) -> None:
        self.files = _TicketFiles(Path(directory))
        self.printer_name = printer_name
        self.platform = platform or sys.platform

    def command(self, path: Path, copies: int) -> list[str]:
        lp = shutil.which("lp")
        if lp:
            cmd = [lp, "-n", str(max(1, copies))]
            if self.printer_name:
                cmd += ["-d", self.printer_name]
            return [*cmd, str(path)]
        lpr = shutil.which("lpr")
        if lpr:
            cmd = [lpr, f"-#{max(1, copies)}"]
            if self.printer_name:
                cmd += ["-P", self.printer_name]
            return [*cmd, str(path)]
        raise PrintError("no 'lp' or 'lpr' command found (install CUPS)")

    def print_ticket(self, ticket: Ticket, copies: int = 1) -> None:
        path = self.files.write(ticket)
        if self.platform.startswith("win"):
            # best-effort: hands the file to the default printer's app, no error feedback
            startfile = getattr(os, "startfile", None)
            if startfile is None:
                raise PrintError("os.startfile is not available")
            try:
                for _ in range(max(1, copies)):
                    startfile(str(path), "print")
            except OSError as exc:
                raise PrintError(f"Windows print failed: {exc}") from exc
            return
        cmd = self.command(path, copies)
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise PrintError(f"print command failed: {exc}") from exc
        if res.returncode != 0:
            raise PrintError(f"print command failed: {(res.stderr or res.stdout).strip()[:200]}")

    def check(self) -> str:
        if self.platform.startswith("win"):
            return "ok (Windows default printer, best-effort)"
        if not (shutil.which("lp") or shutil.which("lpr")):
            return "no lp/lpr command (install CUPS)"
        return self.files.check()


class _EscposPrinter(Printer):
    def __init__(self, columns: int) -> None:
        self.columns = columns

    @abstractmethod
    def _connect(self) -> Any: ...

    def print_ticket(self, ticket: Ticket, copies: int = 1) -> None:
        try:
            dev = self._connect()
        except PrintError:
            raise
        except Exception as exc:
            raise PrintError(f"printer not reachable: {exc}") from exc
        try:
            for _ in range(max(1, copies)):
                for line in ticket.lines:
                    dev.set(align=line.align, bold=line.bold, double_height=line.double,
                            double_width=line.double, normal_textsize=not line.double)
                    dev.text(to_escpos_text(line.text) + "\n")
                dev.set(normal_textsize=True)
                dev.cut()
        except Exception as exc:
            raise PrintError(f"printing failed: {exc}") from exc
        finally:
            close = getattr(dev, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # closing a broken socket must not hide the real error
                    log.debug("printer close failed", exc_info=True)


class EscposNetworkPrinter(_EscposPrinter):
    name = "escpos_network"

    def __init__(self, host: str, port: int = 9100, columns: int = 48) -> None:
        super().__init__(columns)
        self.host = host
        self.port = port

    def _connect(self) -> Any:
        if not self.host:
            raise PrintError("PRINTER_HOST is not set")
        from escpos.printer import Network

        return Network(self.host, port=self.port, timeout=5)

    def check(self) -> str:
        if not self.host:
            return "PRINTER_HOST is not set"
        import socket

        try:
            with socket.create_connection((self.host, self.port), timeout=2):
                return "ok"
        except OSError as exc:
            return f"printer {self.host}:{self.port} not reachable ({exc.__class__.__name__})"


class EscposUsbPrinter(_EscposPrinter):
    name = "escpos_usb"

    def __init__(self, vendor_id: str, product_id: str, columns: int = 48) -> None:
        super().__init__(columns)
        self.vendor_id = vendor_id
        self.product_id = product_id

    def _ids(self) -> tuple[int, int]:
        try:
            return int(self.vendor_id, 16), int(self.product_id, 16)
        except ValueError as exc:
            raise PrintError("PRINTER_USB_VENDOR_ID / PRINTER_USB_PRODUCT_ID must be hex "
                             "like 0x0416") from exc

    def _connect(self) -> Any:
        vid, pid = self._ids()
        from escpos.printer import Usb

        return Usb(vid, pid)

    def check(self) -> str:
        try:
            self._ids()
        except PrintError as exc:
            return str(exc)
        try:
            import usb.core  # noqa: F401
        except ImportError:
            return "pyusb not installed (pip install -e '.[usb]')"
        return "ok"


def build_printer(settings: Settings) -> Printer:
    backend = settings.printer_backend
    if backend == "escpos_network":
        return EscposNetworkPrinter(settings.printer_host, settings.printer_port,
                                    settings.printer_columns)
    if backend == "escpos_usb":
        return EscposUsbPrinter(settings.printer_usb_vendor_id, settings.printer_usb_product_id,
                                settings.printer_columns)
    if backend == "system":
        return SystemPrinter(settings.tickets_dir, settings.printer_name)
    if backend == "none":
        return NullPrinter()
    return FilePrinter(settings.tickets_dir)
