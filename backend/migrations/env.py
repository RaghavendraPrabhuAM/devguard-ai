"""Alembic environment.

The database URL always comes from app settings (DATABASE_URL), never from alembic.ini,
so there is one source of truth and no password in a committed file.
Tests can pass a URL with:  alembic -x db_url=postgresql://... upgrade head
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

import app.models  # noqa: F401  registers every table on Base.metadata
from app.core.config import get_settings
from app.database.base import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _url() -> str:
    override = context.get_x_argument(as_dictionary=True).get("db_url")
    if override:
        return override.replace("postgresql://", "postgresql+psycopg://", 1)
    return get_settings().sqlalchemy_database_url


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = config.attributes.get("connection")
    if connectable is not None:  # tests hand us an existing connection
        _run(connectable)
        return
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        _run(connection)


def include_object(obj, name, type_, reflected, compare_to):
    # LangGraph's checkpointer manages its own tables (checkpoints, checkpoint_*);
    # don't let autogenerate propose dropping them.
    if type_ == "table" and reflected and compare_to is None and name.startswith("checkpoint"):
        return False
    return True


def _run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
