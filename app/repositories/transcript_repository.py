"""Persistence layer for the ``Transcript`` entity.

Stores and retrieves transcript rows produced upstream by a
transcription provider (e.g. Whisper). This repository never invokes
transcription itself — see the module docstring in
:mod:`app.repositories.base` for why the mapped ``Transcript`` class
is injected rather than imported.
"""

from __future__ import annotations

from typing import Any, Generic, Optional, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository

T = TypeVar("T")

__all__ = ["TranscriptRepository"]


class TranscriptRepository(BaseRepository[T], Generic[T]):
    """Repository encapsulating every persistence operation on ``Transcript`` rows."""

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        """Bind this repository to a session and the ``Transcript`` mapped class.

        Args:
            session: The shared ``AsyncSession`` to operate on.
            model: The mapped ``Transcript`` entity class.
        """
        super().__init__(session, model)

    async def save(self, entity: T) -> T:
        """Persist a new transcript.

        Args:
            entity: A fully constructed, not-yet-persisted transcript
                instance.

        Returns:
            The persisted transcript, refreshed with database-generated
            values.
        """
        return await self.create(entity)

    async def update(self, transcript_id: Any, **values: Any) -> Optional[T]:  # type: ignore[override]
        """Update an existing transcript's fields.

        Args:
            transcript_id: The primary key of the transcript to
                update.
            **values: Column-name/value pairs to assign.

        Returns:
            The updated transcript, or ``None`` if no transcript with
            ``transcript_id`` exists.
        """
        return await super().update(transcript_id, **values)

    async def delete(self, transcript_id: Any) -> bool:  # type: ignore[override]
        """Delete a transcript by primary key.

        Args:
            transcript_id: The primary key of the transcript to
                delete.

        Returns:
            ``True`` if a row was deleted, ``False`` otherwise.
        """
        return await super().delete(transcript_id)

    async def get(self, video_id: Any) -> Optional[T]:
        """Fetch the transcript belonging to a given video.

        Args:
            video_id: The owning video's primary key.

        Returns:
            The matching transcript, or ``None`` if no transcript
            exists for this video.
        """
        matches = await self.list(limit=1, video_id=video_id)
        return matches[0] if matches else None

    async def exists(self, **filters: Any) -> bool:  # type: ignore[override]
        """Check whether a transcript matching the given filters exists.

        Args:
            **filters: Column-name/value pairs, e.g. ``video_id=...``.

        Returns:
            ``True`` if at least one matching transcript exists.
        """
        return await super().exists(**filters)
