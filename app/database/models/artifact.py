"""``Artifact`` ORM model.

Tracks generated-output records for a video (a transcript export, a
summary document, etc.) — the row is metadata; the bytes live in
Storage under ``object_key``.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base

__all__ = ["Artifact"]


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


class Artifact(Base):
    """A single generated-output record for a video.

    Attributes:
        id: Primary key.
        video_id: Primary key of the owning :class:`~app.database.models.video.Video`.
        type: Artifact kind (e.g. ``"transcript_export"``,
            ``"summary"``).
        status: Lifecycle status (``"pending"``, ``"completed"``,
            ``"failed"``).
        object_key: Storage key the artifact's bytes live under, once
            written.
        created_at: When the artifact record was created.
        updated_at: When the artifact record was last modified.
    """

    __tablename__ = "artifacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    object_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )
