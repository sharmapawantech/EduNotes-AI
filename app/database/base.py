"""Declarative base for future ORM models.

This module defines the single :class:`Base` every future SQLAlchemy
model (``Video``, ``Quiz``, ``Flashcard``, ``User``, etc. — none of
which are defined in this phase) must inherit from, plus a shared
``MetaData`` with an explicit naming convention.

The naming convention matters for production correctness, not just
style: without it, SQLAlchemy lets the database driver auto-generate
constraint names, which differ between environments and make Alembic
autogenerate produce unstable migration diffs. Fixing the convention
here, once, means every future migration (added in a later phase —
this phase intentionally leaves ``app/database/migrations/`` empty)
generates deterministic, greppable constraint names.
"""

from __future__ import annotations

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

__all__ = ["Base", "metadata", "NAMING_CONVENTION"]

# Standard, widely-used naming convention (matches Alembic's own
# recommended default). Applied once, here, so every model and every
# future migration is consistent without each having to repeat it.
NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Base(DeclarativeBase):
    """Shared declarative base for every ORM model in the application.

    No model classes are defined here or anywhere in this phase (see
    ``app/database/models/__init__.py``) — this class exists purely so
    the Database Infrastructure Layer is complete and ready for the
    Service Layer to define models against, without needing to revisit
    engine, session, or metadata configuration at that point.
    """

    metadata = metadata
