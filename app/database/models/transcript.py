"""``Transcript`` ORM model.

Stores service-layer metadata about a video's transcript: which
language it was detected/transcribed as, and where the legacy
:class:`~app.gateways.transcription.TranscriptionGateway` wrote the
underlying JSON artifact. The transcript *text* is persisted here for
querying/auditing; the authoritative on-disk artifact remains owned by
the Gateway Layer.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base

__all__ = ["Transcript"]


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


class Transcript(Base):
    """A video's transcript metadata and full text.

    Attributes:
        id: Primary key.
        video_id: Primary key of the owning :class:`~app.database.models.video.Video`.
            One transcript per video.
        language: Detected/transcribed language code (e.g. ``"hi"``,
            ``"en"``).
        full_text: The complete transcript text.
        output_path: Filesystem path of the legacy JSON artifact, as
            reported by :class:`~app.gateways.types.TranscriptionResult`.
        created_at: When the transcript record was created.
    """

    __tablename__ = "transcripts"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(
        ForeignKey("videos.id"), unique=True, nullable=False, index=True
    )
    language: Mapped[str] = mapped_column(String(16), nullable=False)
    full_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    output_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)
