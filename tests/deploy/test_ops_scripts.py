"""setup_env, backup, purge_old and reset_db."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.clock import utcnow
from app.db.base import make_engine, make_session_factory
from app.db.models import Customer, Order
from scripts import backup, purge_old, reset_db, setup_env
from scripts.seed import seed

EXAMPLE = "APP_SECRET_KEY=\nMETA_VERIFY_TOKEN=\nKITCHEN_PASSWORD=\nKITCHEN_NAME=Test\n"


# ---------------------------------------------------------------- setup_env

def test_setup_env_creates_env_and_fills_secrets(tmp_path, out):
    example = tmp_path / ".env.example"
    example.write_text(EXAMPLE)
    env = tmp_path / ".env"
    made = setup_env.prepare(env, example, out)
    assert set(made) == {"APP_SECRET_KEY", "META_VERIFY_TOKEN", "KITCHEN_PASSWORD"}
    text = env.read_text()
    assert f"APP_SECRET_KEY={made['APP_SECRET_KEY']}" in text
    assert "KITCHEN_NAME=Test" in text
    assert example.read_text() == EXAMPLE            # template untouched
    assert (tmp_path / "data" / "orders").is_dir()
    assert "Kitchen screen login" in out.getvalue()


def test_setup_env_never_overwrites_values(tmp_path, out):
    example = tmp_path / ".env.example"
    example.write_text(EXAMPLE)
    env = tmp_path / ".env"
    env.write_text("APP_SECRET_KEY=mine\nMETA_VERIFY_TOKEN=\nKITCHEN_PASSWORD=pw\n")
    made = setup_env.prepare(env, example, out)
    assert list(made) == ["META_VERIFY_TOKEN"]
    text = env.read_text()
    assert "APP_SECRET_KEY=mine" in text and "KITCHEN_PASSWORD=pw" in text
    assert setup_env.prepare(env, example, out) == {}   # second run: nothing to do


def test_setup_env_missing_example(tmp_path, out):
    assert setup_env.main(["--env", str(tmp_path / ".env"),
                           "--example", str(tmp_path / "nope")], out=out) == 1


def test_env_example_has_blank_generated_keys():
    text = (setup_env.ROOT / ".env.example").read_text()
    for key in setup_env.GENERATED:
        assert f"\n{key}=\n" in text


# ---------------------------------------------------------------- backup

def test_backup_copies_db_and_excel(settings, tmp_path, out):
    seed(settings, 3, with_excel=True, out=out)
    dest = backup.run_backup(settings, tmp_path / "backups", out=out)
    db_copy = dest / "t.db"
    assert db_copy.exists()
    with sqlite3.connect(db_copy) as conn:
        assert conn.execute("select count(*) from orders").fetchone()[0] == 3
    assert list((dest / "orders").glob("orders-*.xlsx"))


def test_backup_skips_lock_files_and_missing_db(settings, tmp_path, out):
    excel = tmp_path / "orders"
    excel.mkdir()
    (excel / "~$orders-2026-12.xlsx").write_text("lock")
    (excel / "orders-2026-12.xlsx").write_text("x")
    dest = backup.run_backup(settings, tmp_path / "b", out=out)
    assert [p.name for p in (dest / "orders").iterdir()] == ["orders-2026-12.xlsx"]
    assert "does not exist yet" in out.getvalue()


def test_backup_prunes_old_and_handles_same_second(settings, tmp_path, out):
    root = tmp_path / "b"
    base = datetime(2026, 12, 1, 10, 0, 0)
    for i in range(4):
        backup.run_backup(settings, root, keep=0, now=base + timedelta(days=i), out=out)
    same = backup.run_backup(settings, root, keep=0, now=base + timedelta(days=3), out=out)
    assert same.name.endswith("-2")
    (root / "keep-me").mkdir()
    removed = backup.prune(root, 2)
    assert len(removed) == 3
    assert sorted(p.name for p in root.iterdir()) == ["20261204-100000", "20261204-100000-2",
                                                      "keep-me"]


# ---------------------------------------------------------------- purge_old

def _age_orders(settings, days: int) -> None:
    engine = make_engine(settings.database_url)
    old = utcnow() - timedelta(days=days)
    with make_session_factory(engine)() as db, db.begin():
        for o in db.scalars(select(Order)):
            o.created_at = old
        for c in db.scalars(select(Customer)):
            c.updated_at = old
    engine.dispose()


def test_purge_anonymises_old_orders_keeps_totals(settings, out):
    seed(settings, 4, out=out)
    assert purge_old.purge(settings, 180).orders == 0
    _age_orders(settings, 200)
    dry = purge_old.purge(settings, 180, dry_run=True)
    assert dry.orders == 4 and dry.customers > 0
    res = purge_old.purge(settings, 180)
    assert res == dry
    engine = make_engine(settings.database_url)
    with make_session_factory(engine)() as db:
        orders = list(db.scalars(select(Order)))
        assert all(o.customer_name == purge_old.REMOVED and o.note is None for o in orders)
        assert all(o.total > 0 for o in orders)
        assert all(c.phone is None for c in db.scalars(select(Customer)))
    engine.dispose()
    assert purge_old.purge(settings, 180).orders == 0   # idempotent


def test_purge_rejects_zero_days(settings, out):
    assert purge_old.main(["--days", "0"], settings=settings, out=out) == 2


# ---------------------------------------------------------------- reset_db

def test_reset_db_backs_up_then_empties(settings, tmp_path, out):
    seed(settings, 3, with_excel=True, out=out)
    rc = reset_db.main(["--yes", "--backups", str(tmp_path / "bk")], settings=settings, out=out)
    assert rc == 0
    with sqlite3.connect(tmp_path / "t.db") as conn:
        assert conn.execute("select count(*) from orders").fetchone()[0] == 0
    [dest] = list((tmp_path / "bk").iterdir())
    assert (dest / "t.db").exists() and list((dest / "orders-moved").iterdir())
    assert not any((tmp_path / "orders").iterdir())


def test_reset_db_needs_confirmation(settings, tmp_path, out):
    import io

    rc = reset_db.main(["--backups", str(tmp_path / "bk")], settings=settings, out=out,
                       inp=io.StringIO("no\n"))
    assert rc == 1 and not (tmp_path / "bk").exists()
