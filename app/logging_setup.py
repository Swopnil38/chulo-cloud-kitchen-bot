"""Logging: console + rotating file, with phone numbers masked."""
from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_PHONE_RE = re.compile(r"(?<!\d)(?:\+?977[- ]?)?(9[678])(\d{6})(\d{2})(?!\d)")


class PhoneMaskFilter(logging.Filter):
    """Mask Nepali mobile numbers in log records: 9812345678 -> 98******78."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover - malformed record args
            return True
        masked = _PHONE_RE.sub(lambda m: f"{m.group(1)}******{m.group(3)}", msg)
        if masked != msg:
            record.msg = masked
            record.args = None
        return True


_CONFIGURED = False


def setup_logging(level: str = "INFO", log_dir: str | Path | None = None) -> None:
    global _CONFIGURED
    root = logging.getLogger()
    root.setLevel(level.upper())
    if _CONFIGURED:
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    console.addFilter(PhoneMaskFilter())
    root.addHandler(console)
    if log_dir is not None:
        path = Path(log_dir)
        path.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(path / "app.log", maxBytes=2 * 1024 * 1024, backupCount=5,
                                 encoding="utf-8")
        fh.setFormatter(fmt)
        fh.addFilter(PhoneMaskFilter())
        root.addHandler(fh)
    _CONFIGURED = True
