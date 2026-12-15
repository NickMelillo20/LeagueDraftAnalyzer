"""Base class for all SQLAlchemy table models.

Every table we add (champions, matches, stats...) subclasses `Base`. Alembic reads
`Base.metadata` to work out what migrations to generate.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
