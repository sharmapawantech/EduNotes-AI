"""Persistence layer for the ``Flashcard`` entity.

Stores flashcards and their spaced-repetition progress. This
repository never computes scheduling/spacing decisions — it only
persists whatever due date and progress values the Service Layer
computes; see the module docstring in :mod:`app.repositories.base` for
why the mapped ``Flashcard`` class is injected rather than imported.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Generic, Optional, TypeVar

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository
from app.repositories.exceptions import RepositoryError

T = TypeVar("T")

__all__ = ["FlashcardRepository"]


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


class FlashcardRepository(BaseRepository[T], Generic[T]):
    """Repository encapsulating every persistence operation on ``Flashcard`` rows."""

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        """Bind this repository to a session and the ``Flashcard`` mapped class.

        Args:
            session: The shared ``AsyncSession`` to operate on.
            model: The mapped ``Flashcard`` entity class.
        """
        super().__init__(session, model)

    async def find_due(
        self,
        *,
        as_of: Optional[datetime] = None,
        user_id: Optional[Any] = None,
        offset: int = 0,
        limit: int = 100,
    ) -> list[T]:
        """List flashcards whose next-review date has passed.

        Args:
            as_of: The reference time to compare each card's due date
                against. Defaults to now (UTC).
            user_id: Optionally restrict results to one user's cards.
                Only applied if the mapped model defines a ``user_id``
                column.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            Flashcards due for review, ordered by due date ascending.

        Raises:
            RepositoryError: If the mapped model has no ``due_date``
                column, or the query fails.
        """
        due_date_column = getattr(self.model, "due_date", None)
        if due_date_column is None:
            raise RepositoryError(
                f"{self._model_name()} has no 'due_date' field; cannot find due cards.",
                entity_name=self._model_name(),
            )

        reference_time = as_of or _utc_now()
        stmt = select(self.model).where(due_date_column <= reference_time)

        if user_id is not None and hasattr(self.model, "user_id"):
            stmt = stmt.where(getattr(self.model, "user_id") == user_id)

        stmt = stmt.order_by(due_date_column.asc()).offset(offset).limit(limit)

        try:
            result = await self.session.execute(stmt)
        except SQLAlchemyError as exc:
            raise RepositoryError(
                f"Failed to find due {self._model_name()} rows: {exc}",
                entity_name=self._model_name(),
            ) from exc
        return list(result.scalars().all())

    async def find_by_video(
        self,
        video_id: Any,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[T]:
        """List flashcards generated for a given video.

        Args:
            video_id: The owning video's primary key.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            The matching flashcards.
        """
        return await self.list(offset=offset, limit=limit, video_id=video_id)

    async def update_progress(self, flashcard_id: Any, **progress_fields: Any) -> Optional[T]:
        """Update a flashcard's spaced-repetition progress fields.

        Args:
            flashcard_id: The primary key of the flashcard to update.
            **progress_fields: Progress column/value pairs to assign,
                e.g. ``due_date=...``, ``interval=...``,
                ``ease_factor=...``, ``repetitions=...``. Field names
                must match the mapped model's columns.

        Returns:
            The updated flashcard, or ``None`` if no flashcard with
            ``flashcard_id`` exists.
        """
        return await self.update(flashcard_id, **progress_fields)

    async def delete(self, flashcard_id: Any) -> bool:  # type: ignore[override]
        """Delete a flashcard by primary key.

        Args:
            flashcard_id: The primary key of the flashcard to delete.

        Returns:
            ``True`` if a row was deleted, ``False`` otherwise.
        """
        return await super().delete(flashcard_id)
