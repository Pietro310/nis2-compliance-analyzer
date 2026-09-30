"""Alembic migrations must build exactly the schema declared by the ORM models."""

from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from alembic import command
from app.core.config import BACKEND_DIR, get_settings
from app.core.database import Base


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
            diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
        assert diff == [], f"Models and migrations differ: {diff}"
        command.downgrade(cfg, "base")
    finally:
        get_settings.cache_clear()
