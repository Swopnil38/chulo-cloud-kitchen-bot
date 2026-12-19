"""Back up the database and the Excel order files into backups/<YYYYMMDD-HHMMSS>/.

    python -m scripts.backup [--dest backups] [--keep 30]

The SQLite copy uses SQLite's online backup, so it is safe while the bot is running.
Only the newest `--keep` backups are kept (0 keeps all). backups/ is git-ignored.
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import TextIO

from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent.parent
STAMP_FORMAT = "%Y%m%d-%H%M%S"


def sqlite_path(database_url: str) -> Path | None:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        return None
    return Path(url.database)


def backup_sqlite(src: Path, dest: Path) -> None:
    """Consistent copy of a live SQLite database (WAL included)."""
    source = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    try:
        target = sqlite3.connect(dest)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


def copy_excel(excel_dir: Path, dest: Path) -> int:
    """Copy the monthly order files (skips Office/LibreOffice lock files)."""
    if not excel_dir.is_dir():
        return 0
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in sorted(excel_dir.glob("*.xlsx")):
        if f.name.startswith(("~$", ".~lock")):
            continue
        shutil.copy2(f, dest / f.name)
        n += 1
    return n


def prune(dest_root: Path, keep: int) -> list[Path]:
    if keep <= 0 or not dest_root.is_dir():
        return []
    stamped = []
    for d in dest_root.iterdir():
        try:
            datetime.strptime(d.name[:15], STAMP_FORMAT)
        except ValueError:
            continue
        if d.is_dir():
            stamped.append(d)
    stamped.sort(key=lambda p: p.name)
    removed = stamped[:-keep] if len(stamped) > keep else []
    for d in removed:
        shutil.rmtree(d)
    return removed


def run_backup(settings, dest_root: Path, *, keep: int = 30, now: datetime | None = None,
               out: TextIO = sys.stdout) -> Path:
    stamp = (now or datetime.now()).strftime(STAMP_FORMAT)
    dest = dest_root / stamp
    n = 1
    while dest.exists():   # two backups in the same second
        n += 1
        dest = dest_root / f"{stamp}-{n}"
    dest.mkdir(parents=True)
    db = sqlite_path(settings.database_url)
    if db is None:
        out.write(f"Database {settings.database_url} is not a SQLite file: not copied\n")
    elif not db.exists():
        out.write(f"Database {db} does not exist yet: not copied\n")
    else:
        backup_sqlite(db, dest / db.name)
        out.write(f"Database -> {dest / db.name}\n")
    n = copy_excel(Path(settings.excel_dir), dest / "orders")
    out.write(f"Excel: {n} file(s) -> {dest / 'orders'}\n")
    for old in prune(dest_root, keep):
        out.write(f"Removed old backup {old.name}\n")
    return dest


def main(argv: Sequence[str] | None = None, *, settings=None, out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.backup",
                                     description=__doc__.split("\n")[0])
    parser.add_argument("--dest", default="backups", help="backup folder (default backups/)")
    parser.add_argument("--keep", type=int, default=30, help="keep the newest N backups (30)")
    args = parser.parse_args(argv)
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    dest = run_backup(settings, Path(args.dest), keep=args.keep, out=out)
    out.write(f"Backup done: {dest}\n")
    return 0


if __name__ == "__main__":
    import os

    os.chdir(ROOT)
    raise SystemExit(main())
