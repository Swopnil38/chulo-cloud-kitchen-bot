"""SQLAlchemy engine, session factory and schema initialisation (SQLite, WAL)."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import DateTime, Engine, create_engine, event, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator

SCHEMA_VERSION = 3

# columns added after v1: (table, column, SQLite definition). create_all never alters an existing
# table, so init_db adds these to databases made by an older version.
_ADDED_COLUMNS = [
    ("orders", "age_check", "BOOLEAN NOT NULL DEFAULT 0"),
    ("orders", "discount", "INTEGER NOT NULL DEFAULT 0"),
    ("orders", "offer_note", "VARCHAR(300)"),
    ("orders", "deliver_at", "DATETIME"),
]


class UTCDateTime(TypeDecorator[datetime]):
    """Store timezone-aware UTC datetimes; SQLite returns naive values, so re-attach UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class Base(DeclarativeBase):
    pass


def _ensure_sqlite_dir(database_url: str) -> None:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite":
        return
    db = url.database
    if db and db != ":memory:" and not db.startswith("file:"):
        Path(db).expanduser().parent.mkdir(parents=True, exist_ok=True)


def make_engine(database_url: str) -> Engine:
    url = make_url(database_url)
    is_sqlite = url.get_backend_name() == "sqlite"
    kwargs: dict = {}
    if is_sqlite:
        _ensure_sqlite_dir(database_url)
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(database_url, **kwargs)

    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _on_connect(dbapi_conn, _record) -> None:
            # let SQLAlchemy control transactions (documented pysqlite recipe)
            dbapi_conn.isolation_level = None
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        @event.listens_for(engine, "begin")
        def _on_begin(conn) -> None:
            conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def init_db(engine: Engine) -> None:
    from app.db import models  # noqa: F401  (register tables)
    from app.db.models import SchemaVersion

    Base.metadata.create_all(engine)
    _add_missing_columns(engine)
    factory = make_session_factory(engine)
    with factory() as db, db.begin():
        row = db.scalar(select(SchemaVersion))
        if row is None:
            db.add(SchemaVersion(version=SCHEMA_VERSION))
        elif row.version < SCHEMA_VERSION:
            row.version = SCHEMA_VERSION


def _add_missing_columns(engine: Engine) -> None:
    """Additive upgrade of an older database (new nullable/defaulted columns only)."""
    with engine.begin() as conn:
        for table, column, definition in _ADDED_COLUMNS:
            have = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            if have and column not in have:
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
