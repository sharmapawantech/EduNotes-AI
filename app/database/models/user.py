"""``User`` ORM model.

Represents an application account. Authentication/authorization
mechanics (password hashing, token issuance) are Service Layer logic
that operates on this model — they are not implemented here.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.config.constants import UserRole
from app.database.base import Base

__all__ = ["User"]


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


class User(Base):
    """An application account.

    Attributes:
        id: Primary key.
        email: Unique, lower-cased account email address.
        full_name: Display name, if provided.
        password_hash: Bcrypt hash of the user's password. Never returned in API responses.
        role: User role (student, teacher, admin).
        created_at: When the account was created.
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default=UserRole.STUDENT.value)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)
