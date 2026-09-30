"""Alembic migrations must build exactly the schema declared by the ORM models."""

from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from alembic import command
from app.core.config import BACKEND_DIR, get_settings
from app.core.database import Base


def include_object(obj, name, type_, reflected, compare_to):  # mirrors alembic/env.py
    return not (type_ == "table" and name and name.startswith("kb_chunks_fts"))


def test_migrations_match_models(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'migr.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    try:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        command.upgrade(cfg, "head")
        engine = create_engine(db_url)
        with engine.connect() as conn:
            ctx = MigrationContext.configure(conn, opts={"include_object": include_object})
            diff = compare_metadata(ctx, Base.metadata)
            fts = conn.exec_driver_sql("SELECT sql FROM sqlite_master WHERE name = 'kb_chunks_fts'").scalar()
        assert fts and "fts5" in fts and "req" in fts  # keyword index created by migration
        assert diff == [], f"Models and migrations differ: {diff}"
        command.downgrade(cfg, "base")
    finally:
        get_settings.cache_clear()
