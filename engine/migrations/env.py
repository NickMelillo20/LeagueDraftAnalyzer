"""Alembic migration environment: connects using the app's settings and models."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine

from engine.config import get_settings

# Importing the models registers their tables on Base.metadata so autogenerate sees them.
from engine.db import models  # noqa: F401, E402
from engine.db.base import Base

config = context.config
if config.config_file_name is not None:
    # disable_existing_loggers=False: otherwise running migrations in-process (as the
    # tests do) silences every logger created before it, including our own.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def database_url() -> str:
    """The URL to migrate. Tests pass their own (the separate test database) through
    `config.attributes["url"]`; everything else uses the app's settings."""
    return config.attributes.get("url") or get_settings().database_url.get_secret_value()


def run_migrations_offline() -> None:
    """Emit SQL to stdout instead of running it (useful to review a migration)."""
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
