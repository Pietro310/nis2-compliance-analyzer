"""Alembic environment wired to the application settings and ORM metadata."""

from logging.config import fileConfig

from alembic import context
from app import models  # noqa: F401  (registers all ORM models on Base.metadata)
from app.core.config import get_settings
from app.core.database import Base, UTCDateTime, create_db_engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


FTS_PREFIX = "kb_chunks_fts"


def include_object(obj, name, type_, reflected, compare_to):  # type: ignore[no-untyped-def]
    """FTS5 virtual tables (and their shadow tables) are managed by hand-written migrations."""
    return not (type_ == "table" and name and name.startswith(FTS_PREFIX))


def render_item(type_, obj, autogen_context):  # type: ignore[no-untyped-def]
    """Render app-level TypeDecorators as plain SQLAlchemy types in migration files,
    so migrations never import application code (they must stay runnable forever)."""
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False
settings = get_settings()
settings.ensure_directories()


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,  # SQLite needs batch mode for ALTER TABLE
        render_item=render_item,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_db_engine(settings.database_url)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            render_item=render_item,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
