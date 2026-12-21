"""``Folder`` ORM model for organizing videos in the library."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

__all__ = ["Folder"]


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``."""
    return datetime.now(timezone.utc)


class Folder(Base):
    """A logical folder grouping educational videos.

    Attributes:
        id: Primary key.
        name: Display name of the folder.
        description: Optional short description.
        parent_id: Optional parent folder primary key for nested folders.
        owner_id: Primary key of the owning :class:`~app.database.models.user.User`.
        created_at: When the folder was created.
        updated_at: When the folder was last modified.
    """

    __tablename__ = "folders"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    parent_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("folders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    owner_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    videos: Mapped[list["Video"]] = relationship(  # type: ignore[name-defined]  # noqa: F821
        "Video",
        back_populates="folder",
        passive_deletes=True,
    )
    children: Mapped[list["Folder"]] = relationship(
        "Folder",
        back_populates="parent",
    )
    parent: Mapped[Optional["Folder"]] = relationship(
        "Folder",
        remote_side=[id],
        back_populates="children",
    )
