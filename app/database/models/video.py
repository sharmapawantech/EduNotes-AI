"""``Video`` ORM model.

Tracks a single uploaded video through the ingestion/processing
lifecycle. This is the row :class:`~app.services.video_service.VideoService`
creates, updates, and queries — it is distinct from (and does not
duplicate) the transcript JSON / FAISS index files the Gateway Layer's
legacy modules manage on disk; ``Video.pipeline_id`` and
``Video.status`` are the coordination link between the two.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

__all__ = ["Video"]


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


class Video(Base):
    """A single uploaded video and its processing lifecycle state.

    Attributes:
        id: Primary key.
        filename: Original uploaded filename. Not unique: different
            users may upload files with the same name (storage keys are UUID-based).
        title: Human-readable title, defaults to ``filename``.
        owner_id: Primary key of the owning :class:`~app.database.models.user.User`.
        course_id: Primary key of the owning :class:`~app.database.models.course.Course`.
        object_key: Storage key (as returned by the Storage Layer) the
            raw video bytes live under.
        status: Lifecycle status (``"pending"``, ``"uploading"``,
            ``"processing"``, ``"ready"``, ``"failed"``,
            ``"cancelled"``).
        pipeline_stage: The pipeline stage currently executing or last
            reached, mirrored from :class:`app.pipelines.states.PipelineState`.
        pipeline_id: Identifier of the associated pipeline execution,
            for correlating with :class:`app.pipelines.manager.PipelineManager`.
        failure_reason: Human-readable failure detail, set when
            ``status == "failed"``.
        quiz_status: Outcome of the last quiz generation (``"ready"`` /
            ``"failed"``; ``None`` = never attempted). Independent of
            ``status``: a failed quiz never makes the video itself failed.
        flashcards_status: Same, for flashcards.
        study_materials_error: The real reason of the last quiz/flashcard
            failure, one ``kind: reason`` line per failed kind.
        created_at: When the video record was created.
        updated_at: When the video record was last modified.
    """

    __tablename__ = "videos"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id"), nullable=True, index=True)
    folder_id: Mapped[int | None] = mapped_column(
        ForeignKey("folders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    chapters_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    object_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    pipeline_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pipeline_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    quiz_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    flashcards_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    study_materials_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    folder: Mapped[Optional["Folder"]] = relationship("Folder", back_populates="videos")  # type: ignore[name-defined]  # noqa: F821
