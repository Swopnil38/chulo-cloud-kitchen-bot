"""Start with an empty database (e.g. remove the demo orders before going live).

    python -m scripts.reset_db [--yes]

Stop the bot first. A backup is made in backups/ before anything is deleted.
Excel files and ticket files are moved into that backup too, so the new month starts clean.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from scripts.backup import run_backup, sqlite_path

ROOT = Path(__file__).resolve().parent.parent


def reset(settings, *, backups: Path, out: TextIO = sys.stdout) -> Path:
    from app.db.base import init_db, make_engine

    dest = run_backup(settings, backups, keep=0, out=out)
    db = sqlite_path(settings.database_url)
    if db is not None:
        for suffix in ("", "-wal", "-shm", "-journal"):
            p = Path(f"{db}{suffix}")
            if p.exists():
                p.unlink()
                out.write(f"Deleted {p}\n")
    for folder, name in ((settings.excel_dir, "orders"), (settings.tickets_dir, "tickets")):
        src = Path(folder)
        if src.is_dir() and any(src.iterdir()):
            target = dest / f"{name}-moved"
            shutil.move(str(src), str(target))
            out.write(f"Moved {src} -> {target}\n")
        src.mkdir(parents=True, exist_ok=True)
    engine = make_engine(settings.database_url)
    try:
        init_db(engine)
    finally:
        engine.dispose()
    out.write(f"Empty database ready: {settings.database_url}\n")
    return dest


def main(argv: Sequence[str] | None = None, *, settings=None, out: TextIO = sys.stdout,
         inp: TextIO = sys.stdin) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.reset_db",
                                     description=__doc__.split("\n")[0])
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    parser.add_argument("--backups", default="backups")
    args = parser.parse_args(argv)
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    if not args.yes:
        out.write("This deletes ALL orders and customers (a backup is made first).\n"
                  "Stop the bot before continuing. Type 'yes' to continue: ")
        out.flush()
        if inp.readline().strip().lower() != "yes":
            out.write("Cancelled.\n")
            return 1
    reset(settings, backups=Path(args.backups), out=out)
    return 0


if __name__ == "__main__":
    import os

    os.chdir(ROOT)
    raise SystemExit(main())
