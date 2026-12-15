"""Shared pytest fixtures.

Database tests run against a SEPARATE test database, never your dev data:
  - TEST_DATABASE_URL if you set it, otherwise
  - your DATABASE_URL with "_test" added to the database name (lda -> lda_test).
It is created automatically on first use and migrated with Alembic, exactly like the
real database, so tests also prove the migrations work.

`db_session` wraps each test in a transaction that is rolled back afterwards, so
tests never leave data behind and can't see each other's rows.

If Postgres isn't running locally, database tests are skipped with a clear message.
In CI (where the CI env var is set) they fail instead, so a broken database setup
can't be silently skipped.
"""

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Connection, create_engine, make_url, text
from sqlalchemy.orm import Session

from engine.config import get_settings

FIXTURES = Path(__file__).parent / "fixtures"
ENGINE_DIR = Path(__file__).resolve().parents[1]


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_database_url() -> URL:
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return make_url(explicit)
    dev = make_url(get_settings().database_url.get_secret_value())
    return dev.set(database=f"{dev.database}_test")


def ensure_database_exists(url: URL) -> None:
    # CREATE DATABASE can't run inside a transaction, hence AUTOCOMMIT. We connect to
    # the server's built-in "postgres" database to do it.
    admin = create_engine(
        url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 2},
    )
    try:
        with admin.connect() as connection:
            exists = connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
            )
            if not exists:
                # The name comes from our own config, not user input; quote it anyway.
                connection.execute(text(f'CREATE DATABASE "{url.database}"'))
    finally:
        admin.dispose()


def migrate(url: URL) -> None:
    config = Config(str(ENGINE_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(ENGINE_DIR / "migrations"))
    # migrations/env.py reads this instead of the app settings.
    config.attributes["url"] = url.render_as_string(hide_password=False)
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def db_connection() -> Iterator[Connection]:
    url = test_database_url()
    try:
        ensure_database_exists(url)
        migrate(url)
        engine = create_engine(url, connect_args={"connect_timeout": 2})
        connection = engine.connect()
    except Exception as error:
        if os.environ.get("CI"):
            raise
        pytest.skip(
            f"Postgres not reachable, skipping database tests ({type(error).__name__}). "
            "Start it with start.cmd or `docker compose up -d`."
        )
    yield connection
    connection.close()
    engine.dispose()


@pytest.fixture
def db_session(db_connection: Connection) -> Iterator[Session]:
    transaction = db_connection.begin()
    # "create_savepoint": code under test may call session.commit(); that only
    # releases a savepoint, and the outer transaction still rolls everything back.
    session = Session(bind=db_connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
