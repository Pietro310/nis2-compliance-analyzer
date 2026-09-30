"""SQLAlchemy engine/session management.

SQLite for now; the only SQLite-specific bits are isolated here so switching
to PostgreSQL is a matter of changing DATABASE_URL.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from functools import lru_cache

from fastapi import Depends
from sqlalchemy import DateTime, Dialect, Engine, TypeDecorator, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for all ORM models (imported by Alembic)."""


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetimes on every backend.

    SQLite does not store time zones and returns naive values: they are
    normalised to UTC on write and re-labelled as UTC on read, so the API
    always emits ISO timestamps with an explicit offset.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is not None and value.tzinfo is not None:
            value = value.astimezone(UTC)
        return value

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value


def _is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


def create_db_engine(url: str) -> Engine:
    connect_args = {"check_same_thread": False} if _is_sqlite(url) else {}
    engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)

    if _is_sqlite(url):

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):  # type: ignore[no-untyped-def]
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()

    return engine


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    settings.ensure_directories()
    return create_db_engine(settings.database_url)


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db(factory: sessionmaker[Session] = Depends(get_session_factory)) -> Iterator[Session]:  # noqa: B008
    """FastAPI dependency yielding a session per request."""
    session = factory()
    try:
        yield session
    finally:
        session.close()


def check_database(engine: Engine) -> tuple[bool, str | None, str | None]:
    """Return (ok, alembic_revision, error_message)."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            revision: str | None = None
            try:
                revision = conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar()
            except Exception:
                revision = None  # migrations not applied yet
        return True, revision, None
    except Exception as exc:  # noqa: BLE001 - reported as status, logged by caller
        return False, None, str(exc)
