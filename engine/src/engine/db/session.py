"""Database engine and session factory.

The SQLAlchemy *engine* holds a pool of connections and is created once per process.
A *session* is a short-lived unit of work (one per request or job) borrowed from it.
"""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from engine.config import get_settings


@lru_cache
def get_engine() -> Engine:
    # pool_pre_ping checks a connection is alive before using it, which avoids
    # errors after the database restarts. connect_timeout (seconds) stops a hung
    # database host from blocking requests such as /health. 2s is psycopg's minimum.
    # It applies per address, so DATABASE_URL uses 127.0.0.1 rather than "localhost"
    # (which can mean trying ::1 first, then 127.0.0.1, doubling the wait).
    url = get_settings().database_url.get_secret_value()
    # A hosted database that sleeps when idle (Neon) needs a few seconds to wake up, so
    # only the local database gets the strict 2 s limit.
    local = make_url(url).host in (None, "127.0.0.1", "localhost", "::1")
    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2 if local else 15},
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine())


def get_session() -> Iterator[Session]:
    """FastAPI dependency: yields a session and always closes it afterwards."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def database_is_reachable(session: Session) -> bool:
    try:
        session.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
